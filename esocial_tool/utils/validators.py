import re

def only_digits(s: str) -> str:
    return re.sub(r"\D+", "", s or "")

def is_date(s: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", (s or "").strip()))

def is_uf(s: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z]{2}", (s or "").strip()))

def is_int(s: str) -> bool:
    return bool(re.fullmatch(r"\d+", (s or "").strip()))

def is_valid_cpf(cpf: str) -> bool:
    d = only_digits(cpf)
    if len(d) != 11 or d == d[0]*11:
        return False
    nums = [int(x) for x in d]
    s1 = sum(nums[i]*(10-i) for i in range(9))
    dv1 = (s1*10) % 11
    dv1 = 0 if dv1 == 10 else dv1
    if dv1 != nums[9]:
        return False
    s2 = sum(nums[i]*(11-i) for i in range(10))
    dv2 = (s2*10) % 11
    dv2 = 0 if dv2 == 10 else dv2
    return dv2 == nums[10]
