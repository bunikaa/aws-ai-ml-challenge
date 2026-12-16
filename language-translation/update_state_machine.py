import json, sys

prefix = sys.argv[1]  # arn:aws:lambda:eu-west-1:<account>:function:
d = json.load(open("/tmp/def.json"))
st = d["States"]


def fn_of(s):
    p = s.get("Parameters") or s.get("Arguments") or {}
    return json.dumps(p) + " " + str(s.get("Resource", ""))


read = next(n for n, s in st.items() if "read-document" in fn_of(s))
save = next(n for n, s in st.items() if "save-document" in fn_of(s))
print("read state:", read, "| save state:", save)


def task(fn, nxt):
    return {
        "Type": "Task",
        "Resource": "arn:aws:states:::lambda:invoke",
        "Parameters": {"FunctionName": prefix + fn, "Payload.$": "$"},
        "OutputPath": "$.Payload",
        "Next": nxt,
    }


st["DetectLanguage"] = task("my-lab-detect-document", "TranslateText")
st["TranslateText"] = task("my-lab-translate-document", save)
st[read].pop("End", None)
st[read]["Next"] = "DetectLanguage"

# remove states nobody can reach any more (old placeholders), otherwise AWS rejects the schema
seen, stack = set(), [d["StartAt"]]
while stack:
    n = stack.pop()
    if n in seen or n not in st:
        continue
    seen.add(n)
    s = st[n]
    stack += [s[k] for k in ("Next", "Default") if k in s]
    stack += [c.get("Next") for c in s.get("Choices", []) + s.get("Catch", [])]
for n in list(st):
    if n not in seen:
        print("removing unreachable state:", n)
        del st[n]

json.dump(d, open("/tmp/new.json", "w"), indent=2)
print(json.dumps(d, indent=2, ensure_ascii=False))
