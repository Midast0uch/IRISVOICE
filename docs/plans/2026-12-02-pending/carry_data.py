R = r'C:\dev\IRISVOICE'


def sub(p, a, b):
    s = open(p, encoding='utf-8').read()
    assert s.count(a) == 1, (p, a)
    open(p, 'w', encoding='utf-8', newline='').write(s.replace(a, b))


NE = R + r'\backend\agent\node_executor.py'
# 1. a call-limit / time-budget close keeps the step's latest data result
sub(NE, '''        logger.info("[run_node] conv=%s closed (%s): %d call(s), success=%s",
                    ctx.conv_id, why, len(calls), ok)
        return NodeResult(ok, summary if ok else (text or ""), calls,
                          "" if ok else (reason or why),
                          last_command_failed=bool(last_command_failed), helped=helped)''',
    '''        logger.info("[run_node] conv=%s closed (%s): %d call(s), success=%s",
                    ctx.conv_id, why, len(calls), ok)
        body = summary if ok else (text or "")
        if last_data is not None:
            # The data the step DID gather stays with it (2026-12-02): closed by the limit, a step returned only its
            # summary and 300-char excerpts, so the reply and the split child that continues it gathered it again.
            blk = last_data[0]
            share = max(ctx.result_chars, NODE_BLOCK_HEAD)
            body = (body.strip() + "\\n\\nTool results:\\n"
                    + (blk if len(blk) <= share else blk[:share] + "\\n[...rest of this result cut...]")).strip()
        return NodeResult(ok, body, calls,
                          "" if ok else (reason or why),
                          last_command_failed=bool(last_command_failed), helped=helped)''')

DL = R + r'\backend\agent\der_loop.py'
sub(DL, '''    prior_summary: str = ""
''', '''    prior_summary: str = ""
    # A split child's carry-over (2026-12-02): the parent's goal and the data the parent already gathered, so the
    # child continues the work instead of fetching it again. Empty for every other node.
    continues: str = ""
    gathered: str = ""
''')

PH = R + r'\backend\agent\kernel\der\physics.py'
sub(PH, '''                    content_summary=_prior_summary,
                    prior_summary=_prior_summary,''', '''                    content_summary=_prior_summary,
                    prior_summary=_prior_summary,
                    continues=(item.description or "")[:300],
                    gathered=_gathered_by(step_result or str(getattr(item, "result", "") or "")),''')
s = open(PH, encoding='utf-8').read()
i = s.index("\nclass ")
s = s[:i] + '''

# What a split parent already gathered: the "Tool results:" part of its step result (the node puts the data there),
# bounded. Measured 2026-12-02: a child told only "RESOLVE: the step stopped before it was done" re-ran its parent's
# searches (cross-step repeats in every split turn).
_GATHERED_MAX = 2500


def _gathered_by(step_result: str) -> str:
    text = step_result or ""
    k = text.find("Tool results:")
    if k < 0:
        return ""
    return text[k + len("Tool results:"):].strip()[:_GATHERED_MAX]
''' + s[i:]
open(PH, 'w', encoding='utf-8', newline='').write(s)

RN = R + r'\backend\agent\kernel\der\run.py'
sub(RN, '''                            if getattr(_rec, "ruled_out", ""):
                                _rec_parts.append(f"RULED OUT: {_rec.ruled_out[:200]}")''', '''                            if getattr(_rec, "continues", ""):
                                _rec_parts.append(f"CONTINUES THE STEP: {_rec.continues[:300]}")
                            if getattr(_rec, "gathered", ""):
                                # bounded (<= 2,500 chars) and only on a split child: re-fetching it costs several
                                # model steps, carrying it costs ~700 tokens once
                                _rec_parts.append("ALREADY GATHERED by that step - use it, do not fetch it again:\\n"
                                                  + _rec.gathered[:2500])
                            if getattr(_rec, "ruled_out", ""):
                                _rec_parts.append(f"RULED OUT: {_rec.ruled_out[:200]}")''')
print("ok")
