#!/usr/bin/env python3
"""Make or edit an image with a model on this machine, through omarchy-local-ai.

  local_image.py status [--json]      free memory, and which image models are installed, running or fit now
  local_image.py generate --prompt TEXT | --prompt-file FILE --out FILE.png
                          [--ref IMAGE ...] [--size 1024x1024] [--seed N] [--model ID] [--keep] [--json]
  local_image.py stop                 stop what this command started and left running (an aborted batch)
  local_image.py selftest             run the checks with stand-ins: no model, no network beyond loopback

Rules:
  - Loopback only: an endpoint outside 127.0.0.1 is refused, and redirects are not followed.
  - The API key is read from its file. It is never printed, saved or put on a command line.
  - It never stops a model it did not start. Without enough memory it exits 3 and names what is running.
  - It never calls a paid service and never downloads weights. With no model installed it exits 4 and
    prints the command that installs one.
  - It stops only what it started, and only if nobody else is using it. --keep leaves the model running
    and records the start (model and systemd InvocationID); the next run without --keep, or `stop`, ends
    it. If someone restarted the model since, the InvocationID differs and the record no longer counts.
    A killed run (SIGKILL) cannot stop its model; `stop` does.
  - One generation at a time (file lock); the next one waits.
  - It never overwrites a file. Next to FILE.png it writes FILE.json: prompt, seed, model, time, sha256.

Exit status: 0 done, 2 usage, 3 not enough memory, 4 no model installed, 5 engine or generation failed
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import io
import json
import mimetypes
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HOME = Path.home()
STATE = HOME / ".local/state"
KEY_FILE = Path(os.environ.get("LOCAL_IMAGE_KEY_FILE", HOME / ".config/omarchy/agent-local/key"))
MANIFESTS = Path(os.environ.get("LOCAL_IMAGE_MANIFESTS", STATE / "omarchy/agent-local/models"))
LOCK = Path(os.environ.get("LOCAL_IMAGE_LOCK", STATE / "local-recipes/image.lock"))
STARTED = Path(os.environ.get("LOCAL_IMAGE_STARTED", STATE / "local-recipes/image-started.json"))
MEMINFO = Path(os.environ.get("LOCAL_IMAGE_MEMINFO", "/proc/meminfo"))
OMARCHY = os.environ.get("LOCAL_IMAGE_OMARCHY", "omarchy")
SYSTEMCTL = os.environ.get("LOCAL_IMAGE_SYSTEMCTL", "systemctl")
UNIT = "omarchy-agent-local-model-{}.service"
# Memory that must stay free for the rest of the machine after the model reaches its peak.
FLOOR_GIB = float(os.environ.get("LOCAL_IMAGE_FLOOR_GIB", "8"))
TIMEOUT_S = float(os.environ.get("LOCAL_IMAGE_TIMEOUT_S", "600"))

# Tried first, in this order; any other installed image model comes after. The first one is tested.
PREFERRED = ["flux2-klein-4b-sdcpp", "z-image-turbo-sdcpp"]


class Failure(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


class Unreachable(Failure):
    """The engine did not answer at all, as when the model was stopped a moment ago."""


def warn(message: str) -> None:
    print(f"local-image: {message}", file=sys.stderr)


def omarchy(*args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([OMARCHY, "models", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Failure(5, f"omarchy models {args[0]}: {e}") from e


def models() -> dict:
    r = omarchy("status", "--json")
    try:
        return dict(json.loads(r.stdout)["models"])
    except (ValueError, KeyError, TypeError) as e:
        raise Failure(5, f"omarchy models status returned no valid JSON (exit {r.returncode})") from e


def available_gib() -> float:
    m = re.search(r"^MemAvailable:\s+(\d+) kB", MEMINFO.read_text(), re.M)
    return int(m.group(1)) / 1048576 if m else 0.0


def peak_gib(model: str) -> float:
    """peak_ram_gib of the installed manifest. Without that number nothing is promised to fit."""
    try:
        return float(json.loads((MANIFESTS / f"{model}.json").read_text())["variant"]["peak_ram_gib"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Failure(5, f"{model}: no peak_ram_gib in its installed manifest") from e


def missing_gib(model: str) -> float:
    return peak_gib(model) + FLOOR_GIB - available_gib()


def running(entry: dict) -> bool:
    return entry.get("unit") == "active"


def no_memory(model: str, entries: dict) -> Failure:
    others = ", ".join(m for m in entries if running(entries[m])) or "none"
    return Failure(3, f"not enough memory: {model} needs {peak_gib(model):g} GiB plus a floor of "
                      f"{FLOOR_GIB:g}, {available_gib():.1f} available. Running models: {others}. "
                      "Nothing was stopped")


def invocation(model: str) -> str:
    """Identity of this start of the unit. Empty when it cannot be read."""
    try:
        r = subprocess.run(
            [SYSTEMCTL, "--user", "show", "-p", "InvocationID", "--value", UNIT.format(model)],
            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def started() -> dict:
    """{model: InvocationID} of what this command started. Unreadable counts as empty: stop nothing."""
    try:
        d = json.loads(STARTED.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def record(model: str, ident: str | None) -> None:
    d = started()
    d.pop(model, None)
    if ident:
        d[model] = ident
    STARTED.parent.mkdir(parents=True, exist_ok=True)
    STARTED.write_text(json.dumps(d) + "\n")


def ours(model: str, entries: dict) -> bool:
    owner = started().get(model)
    return bool(owner) and running(entries.get(model, {})) and invocation(model) == owner


def stop_model(model: str) -> bool:
    """True when it stopped. If someone is using it the engine keeps it, and the record stays."""
    omarchy("stop", "--unless-used", model)
    if running(models().get(model, {})):
        return False
    record(model, None)
    return True


@contextlib.contextmanager
def one_at_a_time():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def stop() -> list[tuple[str, bool]]:
    with one_at_a_time():
        entries, done = models(), []
        for model in started():
            if ours(model, entries):
                done.append((model, stop_model(model)))
            else:
                record(model, None)
        return done


def image_models(entries: dict) -> list[str]:
    found = [m for m in entries if entries[m].get("kind") == "image"]
    return sorted(found, key=lambda m: (PREFERRED.index(m) if m in PREFERRED else len(PREFERRED), m))


def choose(entries: dict, with_refs: bool, wanted: str | None = None) -> str:
    """The wanted one; else the first that is running; else the first installed one that fits."""
    if wanted and wanted in entries and entries[wanted].get("kind") != "image":
        raise Failure(2, f"{wanted} is not an image model")
    installed = [m for m in image_models(entries) if not wanted or m == wanted]
    if not installed:
        raise Failure(4, f"{wanted or 'no image model'}{' is not' if wanted else ''} installed; "
                         f"the operator installs it with: omarchy models use {wanted or PREFERRED[0]}")
    usable = [m for m in installed if entries[m].get("edit")] if with_refs else installed
    if not usable:
        if wanted:
            raise Failure(2, f"{wanted} does not take reference images")
        raise Failure(4, "no installed image model takes reference images; "
                         f"the operator installs one with: omarchy models use {PREFERRED[0]}")
    for model in usable:
        if running(entries[model]):
            return model
    for model in usable:
        if missing_gib(model) <= 0:
            return model
    raise no_memory(usable[0], entries)


def base_url(entry: dict) -> str:
    try:
        u = urllib.parse.urlparse(entry.get("endpoint") or "")
        port = u.port
    except ValueError:
        u, port = urllib.parse.urlparse(""), None
    if u.scheme != "http" or u.hostname != "127.0.0.1" or not port:
        raise Failure(5, "the model's endpoint is not on 127.0.0.1; refused")
    return f"http://127.0.0.1:{port}"


@contextlib.contextmanager
def held(model: str):
    """`omarchy models hold`: while its stdin is open, `stop --unless-used` leaves the model running."""
    p = subprocess.Popen([OMARCHY, "models", "hold", model], stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            p.stdin.close()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def multipart(fields: dict, files: list[tuple[str, bytes]]) -> tuple[bytes, str]:
    mark = uuid.uuid4().hex
    out = b""
    for k, v in fields.items():
        out += f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for i, (name, data) in enumerate(files):
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        out += (f'--{mark}\r\nContent-Disposition: form-data; name="image[]"; '
                f'filename="ref{i}{Path(name).suffix}"\r\nContent-Type: {mime}\r\n\r\n').encode()
        out += data + b"\r\n"
    return out + f"--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}"


def ask(base: str, prompt: str, size: str, seed: int, refs: list[tuple[str, bytes]]) -> bytes:
    # sd-server reads its own options, the seed among them, from a block at the end of the prompt.
    text = f'{prompt}\n<sd_cpp_extra_args>{{"seed": {seed}}}</sd_cpp_extra_args>'
    fields = {"prompt": text, "size": size, "n": 1, "output_format": "png"}
    if refs:
        route = "/v1/images/edits"
        body, kind = multipart(fields, refs)
    else:
        route = "/v1/images/generations"
        body, kind = json.dumps(fields).encode(), "application/json"
    try:
        key = KEY_FILE.read_text().strip()
    except OSError as e:
        raise Failure(5, f"cannot read the API key file {KEY_FILE}: {e.strerror}") from e
    request = urllib.request.Request(base + route, data=body,
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": kind})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_S) as r:
            image = base64.b64decode(json.load(r)["data"][0]["b64_json"])
    except urllib.error.HTTPError as e:
        raise Failure(5, f"{route}: HTTP {e.code}: {e.read()[:300].decode(errors='replace')}") from e
    except OSError as e:
        raise Unreachable(5, f"{route}: {type(e).__name__}: {e}") from e
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise Failure(5, f"{route}: {type(e).__name__}: {e}") from e
    if not image.startswith(b"\x89PNG"):
        raise Failure(5, "the answer is not a PNG")
    return image


def start_model(model: str) -> dict:
    """Start it, record the start as ours and return its status entry."""
    r = omarchy("start", model, timeout=TIMEOUT_S)
    if r.returncode:
        raise Failure(5, f"start {model}: " + (r.stderr or r.stdout).strip()[-300:])
    ident = invocation(model)
    if not ident:
        warn(f"cannot read the systemd InvocationID of {model}: with --keep it stays running until you "
             f"stop it with: omarchy models stop {model}")
    record(model, ident)
    return models().get(model, {})


def check_free(*paths: Path) -> None:
    for path in paths:
        if path.exists() or path.is_symlink():
            raise Failure(2, f"{path} already exists; it is not overwritten")


def read_request(a: argparse.Namespace) -> tuple[str, list[tuple[str, bytes]], Path, Path]:
    try:
        prompt = (Path(a.prompt_file).read_text() if a.prompt_file else a.prompt or "").strip()
        refs = [(Path(r).name, Path(r).read_bytes()) for r in a.ref]
    except (OSError, UnicodeDecodeError) as e:
        raise Failure(2, f"cannot read the input: {e}") from e
    if not prompt:
        raise Failure(2, "the prompt is empty")
    if "sd_cpp_extra_args" in prompt:
        raise Failure(2, "the prompt holds an sd_cpp_extra_args block, which sets server options; refused")
    m = re.fullmatch(r"(\d+)x(\d+)", a.size)
    if not m or any(int(x) % 16 or not 256 <= int(x) <= 2048 for x in m.groups()):
        raise Failure(2, "--size is WIDTHxHEIGHT, multiples of 16, from 256 to 2048")
    out = Path(a.out)
    if out.suffix != ".png":
        raise Failure(2, "--out ends in .png")
    note = out.with_suffix(".json")
    check_free(out, note)
    return prompt, refs, out, note


def generate(a: argparse.Namespace) -> dict:
    try:
        prompt, refs, out, note = read_request(a)
    except Failure:
        # The last run of a batch ends the batch, also when its own arguments are wrong.
        if not a.keep and started():
            with contextlib.suppress(Failure):
                stop()
        raise
    seed = a.seed if a.seed is not None else random.randrange(2**31)
    out.parent.mkdir(parents=True, exist_ok=True)
    with one_at_a_time():
        check_free(out, note)
        entries = models()
        model = choose(entries, bool(refs), a.model)
        started_here = False
        try:
            # Hold first, look after: from here on `stop --unless-used` leaves the model alone. The hold
            # gives no sign that it took effect, so a model that went away is started once more.
            with held(model):
                for last_try in (False, True):
                    entries = models()
                    entry = entries.get(model, {})
                    if not running(entry):
                        if missing_gib(model) > 0:  # it was running when chosen and is gone now
                            raise no_memory(model, entries)
                        started_here = True
                        entry = start_model(model)
                    t = time.monotonic()
                    try:
                        image = ask(base_url(entry), prompt, a.size, seed, refs)
                        break
                    except Unreachable:
                        if last_try or running(models().get(model, {})):
                            raise
                seconds = round(time.monotonic() - t, 1)
            with open(out, "xb") as f:
                f.write(image)
        except FileExistsError as e:
            raise Failure(2, f"{out} appeared during the generation; it is not overwritten") from e
        finally:
            if not a.keep:
                try:
                    if (started_here or ours(model, models())) and not stop_model(model):
                        warn(f"{model} is still running (in use); later: stop")
                except Failure as e:  # failing to stop does not lose the image
                    warn(f"{model} may still be running: {e}")
    info = {"file": out.name, "sha256": hashlib.sha256(image).hexdigest(), "model": model, "seed": seed,
            "size": a.size, "seconds": seconds, "prompt": prompt,
            "refs": [{"file": n, "sha256": hashlib.sha256(d).hexdigest()} for n, d in refs],
            "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    with open(note, "x") as f:
        f.write(json.dumps(info, ensure_ascii=False, indent=1) + "\n")
    return {**info, "path": str(out)}


def status() -> dict:
    entries, rows = models(), []
    for model in image_models(entries) + [m for m in PREFERRED if m not in entries]:
        entry = entries.get(model)
        up = bool(entry) and running(entry)
        rows.append({"model": model, "installed": bool(entry), "running": up,
                     "takes_refs": bool(entry and entry.get("edit")),
                     "fits": bool(entry) and (up or missing_gib(model) <= 0)})
    return {"available_gib": round(available_gib(), 1), "floor_gib": FLOOR_GIB, "models": rows}


# ---------------------------------------------------------------- selftest ---

FAKE_OMARCHY = '''#!/usr/bin/env python3
import json, os, sys
path = os.environ["FAKE_STATE"]; s = json.load(open(path)); a = sys.argv[2:]
s["log"].append(a)
if a[0] == "start" and s.get("start_fails"): s["models"][a[1]]["unit"] = "failed"
elif a[0] == "start":
    s["n"] = s.get("n", 0) + 1; s["models"][a[1]].update(unit="active", inv=f"inv{s['n']}")
if a[0] == "stop" and not s.get("in_use"): s["models"][a[-1]].update(unit="inactive", inv="")
if a[0] != "hold": json.dump(s, open(path, "w"))
if a[0] == "hold": open(path + ".holds", "a").write(a[1] + "\\n"); sys.stdin.read()
if a[0] == "status": print(json.dumps({"models": s["models"]}))
sys.exit(1 if a[0] == "start" and s.get("start_fails") else 0)
'''
FAKE_SYSTEMCTL = '''#!/usr/bin/env python3
import json, os, sys
m = sys.argv[-1].removeprefix("omarchy-agent-local-model-").removesuffix(".service")
s = json.load(open(os.environ["FAKE_STATE"]))
print("" if s.get("no_inv") else s["models"][m]["inv"])
'''


def selftest() -> int:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    global KEY_FILE, MANIFESTS, LOCK, STARTED, MEMINFO, OMARCHY, SYSTEMCTL
    failures, requests, reply = [], [], {"status": 200, "body": b"\x89PNGx"}
    count = [0]

    def check(name, cond):
        count[0] += 1
        if not cond:
            failures.append(name)
            print("FAIL:", name)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append((self.path, self.headers["Authorization"], body))
            if reply.pop("vanish", None):  # someone stopped the model as the request arrived
                s = json.loads(state.read_text())
                s["models"][flux].update(unit="inactive", inv="")
                state.write_text(json.dumps(s))
                self.close_connection = True
                return
            self.send_response(reply["status"])
            if reply["status"] == 302:
                self.send_header("Location", "/elsewhere")
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"b64_json": base64.b64encode(reply["body"]).decode()}]}).encode())

        def do_GET(self):
            requests.append((self.path, self.headers["Authorization"], b""))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as d:
        t = Path(d)
        KEY_FILE, MANIFESTS, LOCK, MEMINFO = t / "key", t, t / "state/lock", t / "mem"
        STARTED = t / "state/started.json"
        for name, text in (("omarchy", FAKE_OMARCHY), ("systemctl", FAKE_SYSTEMCTL)):
            (t / name).write_text(text)
            (t / name).chmod(0o700)
        OMARCHY, SYSTEMCTL = str(t / "omarchy"), str(t / "systemctl")
        KEY_FILE.write_text("fake-key\n")
        state = t / "fake-state"
        os.environ["FAKE_STATE"] = str(state)
        flux, zimage, text_model = "flux2-klein-4b-sdcpp", "z-image-turbo-sdcpp", "some-text-model"
        for m, p in ((flux, 12), (zimage, 15), (text_model, 51)):
            (t / f"{m}.json").write_text(json.dumps({"variant": {"peak_ram_gib": p}}))

        def setup(free, installed=(flux, zimage, text_model), up=(), end=None, **extra):
            end = end or f"http://127.0.0.1:{server.server_port}/v1"
            MEMINFO.write_text(f"MemAvailable: {int(free * 1048576)} kB\n")
            state.write_text(json.dumps({"log": [], **extra, "models": {
                m: {"kind": "text" if m == text_model else "image", "edit": m == flux, "endpoint": end,
                    "unit": "active" if m in up else "inactive", "inv": "someone-else" if m in up else ""}
                for m in installed}}))

        def run(**k):
            a = argparse.Namespace(**{"prompt": "p", "prompt_file": None, "out": str(t / f"{uuid.uuid4().hex}.png"),
                                      "ref": [], "size": "1024x1024", "seed": 7, "model": None, "keep": False, **k})
            try:
                return 0, generate(a)
            except Failure as e:
                return e.code, str(e)

        def change(**k):
            s = json.loads(state.read_text())
            s.update(k)
            state.write_text(json.dumps(s))

        def log():
            return json.loads(state.read_text())["log"]

        def actions():
            return [x[0] for x in log() if x[0] in ("start", "stop")]

        setup(50)
        c, i = run()
        check("generates with the first preferred model",
              c == 0 and i["model"] == flux and Path(i["path"]).read_bytes() == b"\x89PNGx")
        check("starts and stops what it started", actions() == ["start", "stop"])
        check("stops only with --unless-used", ["stop", "--unless-used", flux] in log())
        check("holds the model while it works", Path(f"{state}.holds").read_text().split() == [flux])
        check("sends the seed", b'\\"seed\\": 7' in requests[-1][2] and requests[-1][0] == "/v1/images/generations")
        note = Path(i["path"]).with_suffix(".json").read_text()
        check("the key goes only in the header",
              requests[-1][1] == "Bearer fake-key" and "fake-key" not in state.read_text() + note)
        check("the note has no directory in it", str(t) not in note and json.loads(note)["seed"] == 7)
        setup(50, up=(flux,))
        check("leaves a model that was already running", run()[0] == 0 and actions() == [])
        setup(5, up=(flux,))
        check("a running model needs no new memory", run()[0] == 0)
        setup(50)
        check("--keep leaves it running", run(keep=True)[0] == 0 and actions() == ["start"])
        check("batch: the last run without --keep stops it",
              run(keep=True)[0] == 0 and run()[0] == 0 and actions() == ["start", "stop"] and started() == {})
        setup(50)
        run(keep=True)
        check("stop ends an aborted batch, once",
              stop() == [(flux, True)] and stop() == [] and actions() == ["start", "stop"])
        setup(50)
        run(keep=True)
        restarted = json.loads(state.read_text())["models"]
        restarted[flux]["inv"] = "someone-else"
        change(models=restarted)
        check("an old record does not stop someone else's start",
              run()[0] == 0 and stop() == [] and actions() == ["start"])
        setup(50)
        run(keep=True)
        change(in_use=True)
        check("in use: stays up and stays recorded",
              run()[0] == 0 and flux in started() and stop() == [(flux, False)])
        change(in_use=False)
        check("after the use, stop works", stop() == [(flux, True)])
        setup(50)
        run(keep=True)
        check("a usage error in the last run still ends the batch",
              run(size="1x1")[0] == 2 and started() == {} and actions() == ["start", "stop"])
        setup(50, up=(flux,))
        reply["vanish"] = True
        check("a model stopped by someone else mid-way is started once more",
              run()[0] == 0 and actions() == ["start", "stop"])
        setup(5, up=(flux,))
        reply["vanish"] = True
        check("it is not started again without memory for it", run()[0] == 3 and actions() == [])
        setup(50, no_inv=True)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            run(keep=True)
        check("says so when the start cannot be recorded", "InvocationID" in err.getvalue() and started() == {})
        setup(50)
        STARTED.write_text("garbage")
        check("an unreadable record breaks nothing", run()[0] == 0 and actions() == ["start", "stop"])
        setup(15, up=(text_model,))
        c, msg = run()
        check("not enough memory: exit 3, names the model, stops nothing",
              c == 3 and text_model in msg and actions() == [])
        setup(19.9)
        check("the floor counts", run()[0] == 3)
        setup(50, installed=(text_model,))
        c, msg = run()
        check("no model: exit 4 with the command", c == 4 and f"omarchy models use {flux}" in msg and actions() == [])
        setup(50, installed=(zimage,))
        check("falls to the next installed model", run()[1]["model"] == zimage)
        ref = t / "r.jpg"
        ref.write_bytes(b"JPG")
        check("references need a model that edits", run(ref=[str(ref)])[0] == 4)
        check("a wanted model that cannot edit is refused", run(ref=[str(ref)], model=zimage)[0] == 2)
        setup(50)
        c, i = run(ref=[str(ref), str(ref)])
        check("references go to the edit route", c == 0 and requests[-1][0] == "/v1/images/edits"
              and requests[-1][2].count(b'name="image[]"') == 2 and i["refs"][0]["file"] == "r.jpg")
        check("a missing reference is a usage error", run(ref=[str(t / "no.jpg")])[0] == 2)
        check("a text model is refused", run(model=text_model)[0] == 2)
        check("an unknown model exits 4", run(model="nope")[0] == 4)
        for end in ("http://192.0.2.1:80/v1", "https://127.0.0.1:80/v1", "http://127.0.0.1:bad/v1"):
            setup(50, end=end)
            check(f"refuses {end} and stops the model", run()[0] == 5 and actions() == ["start", "stop"])
        setup(50)
        reply["status"] = 302
        seen = len(requests)
        check("does not follow a redirect", run()[0] == 5 and len(requests) == seen + 1)
        setup(50)
        reply["status"] = 500
        check("HTTP error: exit 5 and the model stops", run()[0] == 5 and actions() == ["start", "stop"])
        reply.update(status=200, body=b"not a png")
        check("an answer that is not a PNG is refused", run()[0] == 5)
        reply["body"] = b"\x89PNGx"
        setup(50, start_fails=True)
        check("a failed start exits 5", run()[0] == 5)
        setup(50)
        key = KEY_FILE.read_text()
        KEY_FILE.unlink()
        check("a missing key exits 5 and the model stops", run()[0] == 5 and actions() == ["start", "stop"])
        KEY_FILE.write_text(key)
        for name in ("there.png", "note.json"):
            (t / name).write_bytes(b"x")
            c, _ = run(out=str((t / name).with_suffix(".png")))
            check(f"does not overwrite {name}", c == 2 and (t / name).read_bytes() == b"x")
        check("refuses a bad size", run(size="1000x1000")[0] == 2 and run(size="128x128")[0] == 2)
        check("refuses an empty prompt", run(prompt=" ")[0] == 2)
        check("refuses server options in the prompt",
              run(prompt='a cat <sd_cpp_extra_args>{"steps": 99}</sd_cpp_extra_args>')[0] == 2)
        setup(50)
        rows = {r["model"]: r for r in status()["models"]}
        check("status lists image models only", set(rows) == {flux, zimage} and rows[flux]["fits"])
    server.shutdown()
    print(f"selftest: {'OK' if not failures else 'FAILED'} ({count[0]} checks, {len(failures)} failures)")
    return 1 if failures else 0


def main() -> int:
    p = argparse.ArgumentParser(prog="local_image.py",
                                description="Make or edit an image with a model on this machine (loopback only)")
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("status", help="memory and image models").add_argument("--json", action="store_true")
    g = s.add_parser("generate", help="make an image, or edit one with --ref")
    q = g.add_mutually_exclusive_group(required=True)
    q.add_argument("--prompt")
    q.add_argument("--prompt-file")
    g.add_argument("--out", required=True, help="PNG to write; never overwritten")
    g.add_argument("--ref", action="append", default=[],
                   help="reference image; repeat it, and call them image 1, image 2 in the prompt")
    g.add_argument("--size", default="1024x1024")
    g.add_argument("--seed", type=int)
    g.add_argument("--model", help="installed model to use instead of the first that fits")
    g.add_argument("--keep", action="store_true", help="leave the model running for the next image of a batch")
    g.add_argument("--json", action="store_true")
    s.add_parser("stop", help="stop what this command started")
    s.add_parser("selftest", help="checks without a model")
    a = p.parse_args()
    if a.cmd == "selftest":
        return selftest()
    # A terminated run still stops the model it started.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        if a.cmd == "status":
            st = status()
            if a.json:
                print(json.dumps(st))
            else:
                print(f"available {st['available_gib']} GiB (floor {st['floor_gib']:g})")
                for r in st["models"]:
                    word = ("running" if r["running"] else "fits" if r["fits"]
                            else "does not fit now" if r["installed"] else "not installed")
                    print(f"  {r['model']:<28} {word}{', takes references' if r['takes_refs'] else ''}")
        elif a.cmd == "stop":
            done = stop()
            print("\n".join(f"{m}: {'stopped' if ok else 'still running (in use)'}" for m, ok in done)
                  or "nothing to stop")
        else:
            i = generate(a)
            print(json.dumps(i, ensure_ascii=False) if a.json
                  else f"{i['path']}  {i['model']}  {i['seconds']} s  seed {i['seed']}")
        return 0
    except Failure as e:
        warn(str(e))
        return e.code


if __name__ == "__main__":
    sys.exit(main())
