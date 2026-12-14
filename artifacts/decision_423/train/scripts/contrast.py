"""Read actual element text fill and estimate the background from adjacent screenshot pixels."""
from pathlib import Path
import re,json,sys
from PIL import Image

def measure(path):
    receipt = json.loads((path/"receipt.json").read_bytes())
    assert not receipt["errors"]
    img = Image.open(path/"06-clarify.png").convert("RGB")
    def lum(rgb):
        v = [x/255 for x in rgb]
        return sum(w*(x/12.92 if x<=0.04045 else ((x+0.055)/1.055)**2.4) for x,w in zip(v,[.2126,.7152,.0722]))
    def rgb(value):
        return tuple(map(int,re.findall(r"\d+",value)))
    result = {}
    for i,(elem,*parents) in enumerate(receipt["contrast"]):
        fg = rgb(elem["textFill"])
        bg = rgb(parents[0]["background"]) if i else img.getpixel((215,320))
        l,h = sorted((lum(fg),lum(bg)))
        result[["clarification","selected_action"][i]] = {"text":fg,"background":bg,"contrast":round((h+.05)/(l+.05),2)}
    return result
r = Path(sys.argv[1])
a = measure(r/"initial/color03")
b = measure(r/"after/full_ui_4.23")
assert len(a) == len(b) == 2 and all(v["contrast"] < 4.5 for v in a.values()) and all(v["contrast"] >= 4.5 for v in b.values())
print(json.dumps({"initial":a,"final":b},indent=2))
