"""Ask Claude which speech units an editor would remove. Only text is sent."""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import progress

BATCH, CONTEXT = 160, 12
TIMEOUT = 900  # seconds

PROMPT = """\
2人で話す日本語ポッドキャストの粗編集をしています。発話を、音の切れ目で区切った「単位」の一覧にしました。
編集者が会話のテンポを良くするために取り除く単位を選んでください。

各行の形式:
番号 話者 直前の間(秒) 長さ(秒) | 聞こえたままのかな | 整形済みの文字起こし
- かなは音声認識の生の出力で、誤りを含みます。フィラーや言いよどみは、かなにだけ残っていることが多いです。
- 整形済みの文字起こしは文脈の把握用です。フィラーが省かれ、時刻のずれで隣の行に入っていることもあります。

取り除くもの:
- filler: 単位全体が、意味のないつなぎ言葉(えー、えーと、あの、まあ、その、なんか、うーん など)や、息や言いよどみだけのもの
- restart: 言い直しや言いかけ。直後により完全な形で言い直されていて、先に言ったほうを丸ごと除けるもの
{extra}
取り除かないもの:
- 指示語としての「あの」「その」、内容のある「なんか」など、除くと意味や文のつながりが変わるもの
- {replies}
- {mixed}
- かなが崩れていて内容を判断できないもの

連続する単位をまとめて除くときは from と to で範囲を示します。除いたあと、残った前後の単位を続けて読んで自然につながることを必ず確かめてください。
{attitude}
番号が {first}〜{last} の単位だけを判断してください。その外側は文脈です。

{lines}
"""

# "extra" and "low" match real edits too rarely to act on (plan.STYLES says what is
# used). They are asked for so that such units are not passed off as better ones.
STYLES = {
    "tight": {
        "kinds": ["filler", "restart", "extra"], "confidence": ["high", "medium", "low"],
        "extra": "- extra: 除いても情報も話の流れも変わらない余分な言葉。意味を足していない「ちょっと」「わりと」「なんか」「まあ」などの"
                 "ぼかし、同じ人による直前の内容の繰り返し、独り言や言いよどみのつなぎ、「そうそうそう」のような返事の連呼の余り\n",
        "replies": "笑い、感情や驚きの表現、会話の受け答えとして必要な返事",
        "mixed": "除くと必要な言葉まで失われる単位(かなを見て判断)",
        "attitude": "この編集者はテンポを重視し、細かいところまで積極的に詰めます。候補は漏らさず挙げ、確信の度合いを confidence で示してください。\n"
                    "high はほぼ確実、medium はどちらかと言えば除く、low は五分五分だが除いても会話が自然につながるものです。"
                    "除くと不自然になるものや意味が変わるものは挙げないでください。"},
    "gentle": {
        "kinds": ["filler", "restart"], "confidence": ["high", "medium"],
        "extra": "",
        "replies": "相手の話への返事や相づち、笑い、感情や驚きの表現",
        "mixed": "フィラーと内容のある言葉が同じ単位に混ざっているもの(かなを見て判断)",
        "attitude": "迷ったら除かないでください。confidence は、ほぼ確実なら high、どちらかと言えば除くなら medium です。"},
}


def _schema(style):
    return {
        "type": "object", "required": ["remove"], "additionalProperties": False,
        "properties": {"remove": {"type": "array", "items": {
            "type": "object", "required": ["from", "to", "kind", "confidence", "reason"],
            "additionalProperties": False,
            "properties": {
                "from": {"type": "integer"}, "to": {"type": "integer"},
                "kind": {"enum": style["kinds"]}, "confidence": {"enum": style["confidence"]},
                "reason": {"type": "string", "description": "15字以内"}}}}}}


def line(u):
    kana = " / ".join(f"{'AB'[i]}:{k}" for i, k in enumerate(u["kana"]) if k) if u["both"] else u["kana"][u["who"]]
    return f"{u['id']} {'AB'[u['who']]} {u['before']:.1f} {u['end'] - u['start']:.1f} | {kana or '(なし)'} | {u['text']}"


def ask(prompt, schema, model, cache_dir, read=lambda answer: answer):
    """One cached, tool-less question to Claude, answered as JSON and passed through `read`.

    An answer that `read` raises on is not cached, and one cached earlier is asked for again.
    """
    key = hashlib.sha256(f"{model}\n{json.dumps(schema)}\n{prompt}".encode()).hexdigest()[:20]
    cache = cache_dir / f"{key}.json"
    if cache.exists():
        answer = json.loads(cache.read_text())
        try:
            result = read(answer)
            progress.advance(cached=True)
            return result
        except Exception:
            pass  # unusable: ask again
    try:
        done = subprocess.run(
            ["claude", "-p", "--safe-mode", "--no-session-persistence", "--tools", "", "--model", model,
             "--output-format", "json", "--json-schema", json.dumps(schema)],
            input=prompt, capture_output=True, text=True, timeout=TIMEOUT, cwd=cache_dir)
    except subprocess.TimeoutExpired:
        raise progress.Failure(f"claude -p gave no answer within {TIMEOUT}s") from None
    if done.returncode:
        raise progress.Failure("claude -p failed", (done.stderr or done.stdout)[-500:])
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        raise progress.Failure("claude -p did not answer in JSON", done.stdout[-500:]) from None
    answer = reply.get("structured_output")
    if reply.get("is_error") or answer is None:
        raise progress.Failure("claude -p gave no usable answer", str(reply.get("result"))[:500])
    result = read(answer)
    cache.write_text(json.dumps(answer, ensure_ascii=False))
    progress.advance(cached=False)
    return result


def judge(units, cache_dir, model, style="tight"):
    """Return [{from, to, kind, confidence, reason}] with validated unit ids."""
    style = STYLES[style]
    words = {k: style[k] for k in ("extra", "replies", "mixed", "attitude")}
    cache_dir.mkdir(parents=True, exist_ok=True)

    def one(at):
        batch = units[at: at + BATCH]
        shown = units[max(0, at - CONTEXT): at + BATCH + CONTEXT]
        first, last = batch[0]["id"], batch[-1]["id"]
        prompt = PROMPT.format(first=first, last=last, lines="\n".join(map(line, shown)), **words)
        return [r for r in ask(prompt, _schema(style), model, cache_dir)["remove"] if first <= r["from"] <= r["to"] <= last]

    batches = range(0, len(units), BATCH)
    progress.expect(len(batches), unit="問")
    with ThreadPoolExecutor(4) as pool:
        return [r for part in pool.map(one, batches) for r in part]
