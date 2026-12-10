#!/usr/bin/env python3
"""英語の文を出さないための見張り役（フック）。

- Stop: 最後の返事に英語の文があれば止め、日本語で書き直させる。
- PreToolUse: AskUserQuestion（ボタンの質問）や、別セッションへの知らせに
  英語の文があれば、そのツールの実行を断る。

コード・コマンド・ファイル名・URL は英語のままでよいので、判定から外す。
"""
import json
import re
import sys

JA = re.compile(r"[぀-ヿ㐀-鿿ｦ-ﾟ]")
WORD = re.compile(r"[A-Za-z][A-Za-z'’-]+")


def strip_allowed(text: str) -> str:
    """英語のままでよい部分（コード・URL・パス・識別子）を消す。"""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)  # コードブロック
    text = re.sub(r"`[^`\n]*`", " ", text)  # インラインコード
    text = re.sub(r"https?://\S+", " ", text)  # URL
    text = re.sub(r"\S*[/\\]\S*", " ", text)  # パス
    text = re.sub(r"\b\S+\.[A-Za-z0-9]{1,5}\b", " ", text)  # file.ts など
    text = re.sub(r"\b\w*[_A-Z0-9]\w*[A-Z_0-9]\w*\b", " ", text, flags=re.A)  # API_KEY, camelCase
    text = re.sub(r"^\s*(Co-Authored-By|Claude-Session):.*$", " ", text, flags=re.M)
    return text


def english_lines(text: str, min_words: int) -> list[str]:
    """日本語を1文字も含まず、英単語が min_words 個以上ある行を返す。"""
    bad = []
    for raw in strip_allowed(text).splitlines():
        line = raw.strip(" \t|#>*-•")
        if not line or JA.search(line):
            continue
        if len(WORD.findall(line)) >= min_words:
            bad.append(raw.strip()[:80])
    return bad


def ja_ratio(text: str) -> float:
    t = strip_allowed(text)
    ja = len(JA.findall(t))
    en = sum(len(w) for w in WORD.findall(t))
    return 1.0 if ja + en == 0 else ja / (ja + en)


def last_assistant_text(data: dict) -> str:
    msg = data.get("last_assistant_message")
    if isinstance(msg, str):
        return msg
    path = data.get("transcript_path")
    if not path:
        return ""
    texts: list[str] = []
    try:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]
    except Exception:
        return ""
    # 最後のユーザー発言より後の、アシスタントの文だけを集める
    for row in reversed(rows):
        kind = row.get("type")
        content = (row.get("message") or {}).get("content")
        if kind == "user":
            if isinstance(content, str) or (
                isinstance(content, list)
                and any(c.get("type") == "text" for c in content if isinstance(c, dict))
            ):
                break
            continue
        if kind == "assistant" and isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") == "text":
                    texts.append(c.get("text", ""))
            if texts:
                break  # 最後の返事だけを見る
    return "\n".join(reversed(texts))


def on_stop(data: dict) -> None:
    text = last_assistant_text(data)
    if not text.strip():
        return
    bad = english_lines(text, 4)
    if bad or ja_ratio(text) < 0.5:
        sample = "\n".join(f"  - {b}" for b in bad[:5]) or "  - （全体の英語の割合が高い）"
        reason = (
            "【日本語ルール違反】最後の返事に英語の文があります。\n"
            f"{sample}\n"
            "ユーザーとの約束は「すべて日本語。英語の文を1文も書かない」です。"
            "いまの返事全体を、やさしい日本語で書き直して出し直してください。"
            "英語のままでよいのは、コード・コマンド・ファイル名・画面のボタン名だけです。"
        )
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))


def collect_strings(tool: str, inp: dict) -> list[str]:
    if tool == "AskUserQuestion":
        out = []
        for q in inp.get("questions") or []:
            out += [q.get("question", ""), q.get("header", "")]
            for o in q.get("options") or []:
                out += [o.get("label", ""), o.get("description", "")]
        return out
    return [str(inp.get("message", ""))]


def on_pre_tool(data: dict) -> None:
    tool = data.get("tool_name", "")
    inp = data.get("tool_input") or {}
    bad = []
    for s in collect_strings(tool, inp):
        if not s:
            continue
        # 短い欄（見出し・選択肢）は2語、長い文は3語の英語で違反とみなす
        bad += english_lines(s, 2 if len(s) < 40 else 3)
    if bad:
        sample = "\n".join(f"  - {b}" for b in bad[:5])
        reason = (
            "【日本語ルール違反】英語の文があるため止めました。\n"
            f"{sample}\n"
            "質問・見出し・選択肢・説明・知らせは、すべてやさしい日本語で書き直して、もう一度呼んでください。"
        )
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                },
                ensure_ascii=False,
            )
        )


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    event = data.get("hook_event_name")
    if event == "Stop":
        on_stop(data)
    elif event == "PreToolUse":
        on_pre_tool(data)


if __name__ == "__main__":
    main()
