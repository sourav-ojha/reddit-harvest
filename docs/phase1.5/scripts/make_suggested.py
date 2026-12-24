"""Make pre-filled review copies of the labelling pages. The blank pages are not touched. Run from the project root:
  python3 docs/phase1.5/scripts/make_suggested.py
Reads data/phase1.5/suggestions/{kind}.json: {item_id: {question: answer, ..., "sure": bool}}.
Exports from these pages are marked "assisted": they are reviewed model suggestions, not independent human labels."""
import json
from pathlib import Path

PRIVATE, SUGGESTIONS = Path("docs/phase1.5/private"), Path("data/phase1.5/suggestions")


def swap(text, old, new):
    assert text.count(old) == 1, f"page layout changed, cannot patch: {old}"
    return text.replace(old, new)


for kind in ("statements", "pairs", "matching"):
    page = (PRIVATE / f"label-{kind}.html").read_text()
    data = json.loads(page.split('<script type="application/json" id="d">')[1].split("</script>")[0])
    raw = json.loads((SUGGESTIONS / f"{kind}.json").read_text())
    questions = {q["key"]: q for q in data["questions"]}
    answers, unsure = {}, []
    for item in data["items"]:
        given = raw[str(item["id"])]
        for key, q in questions.items():
            values = given[key] if q.get("multi") else [given[key]]
            allowed = {v for v, _ in q["options"]}
            assert values and set(values) <= allowed, f"{kind} {item['id']} {key}: {given[key]}"
        answers[str(item["id"])] = {key: given[key] for key in questions}
        if not given.get("sure") or "unsure" in json.dumps(answers[str(item["id"])]):
            unsure.append(str(item["id"]))
    blob = json.dumps({"answers": answers, "unsure": unsure}).replace("<", "\\u003c")

    page = swap(page, "let ans=JSON.parse(localStorage.getItem(KEY)||'{}');",
                "const S=JSON.parse(document.getElementById('s').textContent),mine=JSON.parse(localStorage.getItem(KEY)||'{}');\n"
                "let ans=JSON.parse(localStorage.getItem(KEY+'-assisted')||'null')||"
                "Object.fromEntries(D.items.map(i=>[i.id,{...S.answers[i.id],...mine[i.id]}]));\n"
                "const norm=v=>JSON.stringify(Array.isArray(v)?[...v].sort():v);\n"
                "const changed=it=>D.questions.some(q=>norm((ans[it.id]||{})[q.key])!==norm(S.answers[it.id][q.key]));")
    page = swap(page, "localStorage.setItem(KEY,", "localStorage.setItem(KEY+'-assisted',")
    page = swap(page, "textContent=`${n} of ${D.items.length} done`}",
                "textContent=`${n} of ${D.items.length} filled · ${D.items.filter(changed).length} changed by you`}")
    page = swap(page, "const c=el('div',{className:'card'},el('div',{className:'meta'},it.id));",
                "const c=el('div',{className:'card'},el('div',{className:'meta'},it.id));\n"
                " if(S.unsure.includes(String(it.id))){c.dataset.unsure=1;c.append(el('div',{},el('mark',{},'Suggester was not sure: check this one')))}")
    page = swap(page, "answers:ans},null,1)",
                "assisted:true,answers:ans,suggested:S.answers,suggester_unsure:S.unsure,own_blind:mine},null,1)")
    page = swap(page, "save();</script>",
                "save();\n"
                "const only=el('input',{type:'checkbox'});only.onchange=()=>document.querySelectorAll('.card').forEach(c=>"
                "c.hidden=only.checked&&!c.dataset.unsure);\n"
                "document.getElementById('bar').append(el('label',{},only,` show only the ${S.unsure.length} not-sure items`));</script>")
    page = swap(page, "<p>Read LABELLING-INSTRUCTIONS.md first.",
                "<p><b>Pre-filled with suggestions from a Claude model.</b> Change anything you disagree with. "
                "Read LABELLING-INSTRUCTIONS.md first.")
    page = swap(page, '<script type="application/json" id="d">', f'<script type="application/json" id="s">{blob}</script><script type="application/json" id="d">')
    (PRIVATE / f"label-{kind}-suggested.html").write_text(page)
    print(kind, len(answers), "items,", len(unsure), "flagged not sure")
