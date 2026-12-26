"""Ask Claude which speech units an editor would remove. Only text is sent."""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

BATCH, CONTEXT = 160, 12
KINDS = ("filler", "restart")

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

取り除かないもの:
- 指示語としての「あの」「その」、内容のある「なんか」など、除くと意味や文のつながりが変わるもの
- 相手の話への返事や相づち、笑い、感情や驚きの表現
- フィラーと内容のある言葉が同じ単位に混ざっているもの(かなを見て判断)
- かなが崩れていて内容を判断できないもの

連続する単位をまとめて除くときは from と to で範囲を示します。除いたあと、残った前後の単位を続けて読んで自然につながることを必ず確かめてください。
迷ったら除かないでください。confidence は、ほぼ確実なら high、どちらかと言えば除くなら medium です。
番号が {first}〜{last} の単位だけを判断してください。その外側は文脈です。

{lines}
"""

SCHEMA = {
    "type": "object", "required": ["remove"], "additionalProperties": False,
    "properties": {"remove": {"type": "array", "items": {
        "type": "object", "required": ["from", "to", "kind", "confidence", "reason"],
        "additionalProperties": False,
        "properties": {
            "from": {"type": "integer"}, "to": {"type": "integer"},
            "kind": {"enum": list(KINDS)}, "confidence": {"enum": ["high", "medium"]},
            "reason": {"type": "string", "description": "15字以内"}}}}}}


def _line(u):
    kana = " / ".join(f"{'AB'[i]}:{k}" for i, k in enumerate(u["kana"]) if k) if u["both"] else u["kana"][u["who"]]
    return f"{u['id']} {'AB'[u['who']]} {u['before']:.1f} {u['end'] - u['start']:.1f} | {kana or '(なし)'} | {u['text']}"


def _ask(prompt, model, cache_dir):
    key = hashlib.sha256(f"{model}\n{json.dumps(SCHEMA)}\n{prompt}".encode()).hexdigest()[:20]
    cache = cache_dir / f"{key}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    done = subprocess.run(
        ["claude", "-p", "--safe-mode", "--no-session-persistence", "--tools", "", "--model", model,
         "--output-format", "json", "--json-schema", json.dumps(SCHEMA)],
        input=prompt, capture_output=True, text=True, timeout=900, cwd=cache_dir)
    if done.returncode:
        raise RuntimeError(f"claude -p failed: {(done.stderr or done.stdout)[-500:]}")
    reply = json.loads(done.stdout)
    answer = reply.get("structured_output")
    if reply.get("is_error") or answer is None:
        raise RuntimeError(f"claude -p gave no usable answer: {str(reply.get('result'))[:500]}")
    cache.write_text(json.dumps(answer, ensure_ascii=False))
    return answer


def judge(units, cache_dir, model):
    """Return [{from, to, kind, confidence, reason}] with validated unit ids."""
    cache_dir.mkdir(parents=True, exist_ok=True)

    def one(at):
        batch = units[at: at + BATCH]
        shown = units[max(0, at - CONTEXT): at + BATCH + CONTEXT]
        first, last = batch[0]["id"], batch[-1]["id"]
        prompt = PROMPT.format(first=first, last=last, lines="\n".join(map(_line, shown)))
        return [r for r in _ask(prompt, model, cache_dir)["remove"] if first <= r["from"] <= r["to"] <= last]

    with ThreadPoolExecutor(4) as pool:
        return [r for part in pool.map(one, range(0, len(units), BATCH)) for r in part]
