"""Retrieval expansions. These are search keys only, never reimbursement rules."""

from __future__ import annotations

# Each entry: phrases a clinician might type -> Latin names that appear in the official text.
EXPANSIONS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("tadalafil", "他達拉非", "犀利士", "cialis", "樂軒昂", "adcirca"), ("tadalafil", "adcirca")),
    (("sildenafil", "西地那非", "威而鋼", "revatio"), ("sildenafil", "revatio")),
    (("vardenafil", "伐地那非", "樂威壯"), ("vardenafil",)),
    (("pde5", "pde-5", "第五型磷酸二酯酶", "磷酸二酯酶"), ("tadalafil", "sildenafil")),
    (("tamsulosin", "坦索羅辛", "坦洛新", "哈樂", "harnal"), ("tamsulosin",)),
    (("silodosin", "矽多辛", "西羅多辛", "優列扶", "urief"), ("silodosin",)),
    (("alfuzosin", "阿夫唑嗪", "適尿通"), ("alfuzosin",)),
    (("doxazosin", "多沙唑嗪"), ("doxazosin",)),
    (("dutasteride", "度他雄胺", "適尿通", "avodart"), ("dutasteride",)),
    (("finasteride", "非那雄胺", "波斯卡", "proscar"), ("finasteride",)),
    (("enzalutamide", "恩雜魯胺", "安可坦", "xtandi"), ("enzalutamide", "xtandi")),
    (("abiraterone", "阿比特龍", "澤珂", "zytiga"), ("abiraterone", "zytiga")),
    (("apalutamide", "阿帕他胺", "阿帕魯胺", "厄利達", "erleada"), ("apalutamide", "erleada")),
    (("darolutamide", "達羅他胺", "達洛魯胺", "諾倍戈", "nubeqa"), ("darolutamide", "nubeqa")),
    (("docetaxel", "多西他賽", "歐洲紫杉醇", "taxotere"), ("docetaxel",)),
    (("cabazitaxel", "卡巴他賽"), ("cabazitaxel",)),
    (("olaparib", "奧拉帕利", "奧拉帕尼", "令癌莎", "lynparza"), ("olaparib",)),
    (("niraparib", "尼拉帕利"), ("niraparib",)),
    (("talazoparib", "他拉唑帕利"), ("talazoparib",)),
    (("degarelix", "地加瑞克", "飛尼妥"), ("degarelix",)),
    (("relugolix", "瑞盧戈利", "豪洛威"), ("relugolix",)),
    (("leuprolide", "亮丙瑞林", "柳菩林", "leuprorelin"), ("leuprolide", "leuprorelin")),
    (("goserelin", "戈舍瑞林", "諾雷德"), ("goserelin",)),
    (("pembrolizumab", "派姆單抗", "吉舒達", "keytruda"), ("pembrolizumab", "keytruda")),
    (("nivolumab", "保疾伏", "opdivo"), ("nivolumab",)),
    (("atezolizumab", "癌自禦", "tecentriq"), ("atezolizumab",)),
    (("免疫檢查點",), ("pembrolizumab", "nivolumab", "atezolizumab", "durvalumab")),
    (("evolocumab", "瑞百安", "repatha"), ("evolocumab",)),
    (("alirocumab", "波立達", "praluent"), ("alirocumab",)),
    (("pcsk9",), ("evolocumab", "alirocumab")),
    (("radium-223", "radium 223", "鐳-223", "xofigo"), ("radium-223", "radium")),
    (("denosumab", "針骨保存", "xgeva"), ("denosumab",)),
    # 膀胱灌注液 is a 特殊材料 (D113-2), not a 藥品; brands from the 特材收載品項表.
    (
        (
            "玻尿酸", "玻璃酸", "透明質酸", "hyaluronic", "hyaluronate", "cystistat", "喜仕",
            "hyacyst", "ialuril", "海優樂", "hyauro", "療復", "leofor", "膀胱灌注液",
        ),
        ("玻尿酸", "hyaluronic", "cystistat", "膀胱灌注液"),
    ),
]


def expand_query(text: str) -> list[str]:
    folded = text.lower()
    terms: list[str] = []
    seen: set[str] = set()

    def add(term: str) -> None:
        key = term.strip().lower()
        if len(key) < 2 or key in seen:
            return
        seen.add(key)
        terms.append(key)

    for triggers, extras in EXPANSIONS:
        if any(trigger.lower() in folded for trigger in triggers):
            for extra in extras:
                add(extra)
            for trigger in triggers:
                if trigger.lower() in folded and any("\u4e00" <= ch <= "\u9fff" for ch in trigger):
                    add(trigger)
    return terms
