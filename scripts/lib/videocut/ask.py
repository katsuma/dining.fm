"""One cached question to Claude that may show pictures. Otherwise as `autocut.judge.ask`."""

import base64
import hashlib
import json
import subprocess

import progress

TIMEOUT = 900  # seconds


def ask(prompt, schema, model, cache_dir, pictures=(), read=lambda answer: answer):
    """`pictures` is [(caption, jpeg bytes)]. An answer that `read` raises on is not cached."""
    key = hashlib.sha256(f"{model}\n{json.dumps(schema)}\n{prompt}".encode())
    for caption, data in pictures:
        key.update(caption.encode() + hashlib.sha256(data).digest())
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / f"{key.hexdigest()[:20]}.json"
    if cache.exists():
        try:
            result = read(json.loads(cache.read_text()))
            progress.advance(cached=True)
            return result
        except Exception:
            pass  # unusable: ask again
    for last in (False, True):
        try:
            result = _ask(prompt, schema, model, cache, pictures, read)
            progress.advance(cached=False)
            return result
        except RuntimeError:
            if last:
                raise


def _ask(prompt, schema, model, cache, pictures, read):
    content = [{"type": "text", "text": prompt}]
    for caption, data in pictures:
        content += [{"type": "text", "text": caption}, {"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(data).decode()}}]
    try:
        done = subprocess.run(
            ["claude", "-p", "--safe-mode", "--no-session-persistence", "--tools", "", "--model", model,
             "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
             "--json-schema", json.dumps(schema)],
            input=json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n",
            capture_output=True, text=True, timeout=TIMEOUT, cwd=cache.parent)
    except subprocess.TimeoutExpired:
        raise progress.Failure(f"claude -p gave no answer within {TIMEOUT}s") from None
    replies = []
    for line in done.stdout.splitlines():
        try:
            replies.append(json.loads(line))
        except ValueError:
            pass
    reply = next((r for r in reversed(replies) if isinstance(r, dict) and r.get("type") == "result"), None)
    if done.returncode or reply is None:
        raise progress.Failure("claude -p failed", (done.stderr or done.stdout)[-500:])
    answer = reply.get("structured_output")
    if reply.get("is_error") or answer is None:
        raise progress.Failure("claude -p gave no usable answer", str(reply.get("result"))[:500])
    result = read(answer)
    cache.write_text(json.dumps(answer, ensure_ascii=False))
    return result
