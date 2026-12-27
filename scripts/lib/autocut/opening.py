"""Find where the talk starts, after the sound check. Only text is sent to Claude.

What the published episodes have in common: the recording opens with several
seconds of sound check, and the episode starts at the first sentence after it
that tells the listener something. Isolated "yes"es right before that sentence
are not part of it. The examples in the prompt are made up.
"""

from . import judge

WITHIN = 180.0  # seconds of recording to look at

PROMPT = """\
2人で話す日本語ポッドキャストの録音の冒頭です。録音を始めてしばらくは音量チェックをしていて、その後にトークが始まります。
トークが始まる単位を選んでください。その前はすべて削ります。

各行の形式:
番号 話者 直前の間(秒) 長さ(秒) | 聞こえたままのかな | 整形済みの文字起こし
- かなは音声認識の生の出力で、誤りを含みます。整形済みの文字起こしは、時刻のずれで隣の行に入っていることもあります。

音量チェックの特徴(トークではない):
- 「はい」「はい、はい」「あー」「うん」などが、間を空けて単発で並ぶ
- 意味のない声出し、歌、ふざけた決まり文句の繰り返し
- 2人の間だけの私語や、収録の段取りの相談(「もう一回いこう」「何話すんだっけ」「先に言ったほうがいい」)
- 「間違えた」「もう一回」などと言って、同じ文を頭から言い直した場合の、失敗したほう

トークの始まりの特徴:
- 聴いている人に向けた、意味の通る最初の文。そこからは文が途切れずに続き、相手もそれに応じる
- 「今週は〇〇について話します」のような前置き、近況やあいさつ、タイトルの読み上げも、トークに含む
- 話し始めの言いよどみや笑い、言葉の繰り返しは、失敗ではなくトークに含む
- 文の直前にある単発の「はい」や「あのー」は含めず、文の最初の言葉から始める

例(作った例文):
「はい」「はい」(2秒の間)「はい」「あの」「今週も」「のんびり話していこうと思います」 → 「今週も」の単位
「ららら」「犬と猫の」「あ、間違えた」「犬と猫の話で」「おなじみの番組ですけど」 → 2回目の「犬と猫の話で」の単位
「あー」「もう始めていい?」「いいよ」(1秒の間)「いや、もう年末ですよ」「早いですね」 → 「いや」の単位

答え方:
- start: トークが始まる単位の番号。候補が複数あって迷うときは、早いほう
- topic: start の文が「今週も話していきます」「今週は〇〇について話します」のような予告や、定型のあいさつだけのとき、それが終わった直後の文の最初の単位の番号。start の文がすでに具体的な話なら start と同じ番号
- 音量チェックがなく最初からトークなら、start は最初の番号

{lines}
"""

SCHEMA = {
    "type": "object", "required": ["start", "topic", "reason"], "additionalProperties": False,
    "properties": {"start": {"type": "integer"}, "topic": {"type": "integer"},
                   "reason": {"type": "string", "description": "30字以内"}}}


def find(units, cache_dir, model):
    """Return (start, topic) unit ids; topic >= start is an alternative, later start."""
    head = [u for u in units if u["start"] < WITHIN]
    if not head:
        return 0, 0
    cache_dir.mkdir(parents=True, exist_ok=True)
    answer = judge.ask(PROMPT.format(lines="\n".join(map(judge.line, head))), SCHEMA, model, cache_dir)
    start, topic = answer["start"], answer["topic"]
    if not 0 <= start < len(head):
        raise RuntimeError(f"Claude chose unit {start} as the opening, which does not exist")
    return start, topic if start <= topic < len(head) else start
