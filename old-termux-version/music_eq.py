EQ = {"b": 0, "t": 0}
def eq(m, k):
    if k == "e": EQ["b"] = EQ["t"] = 0
    else:
        x = "b" if k.lower() == "b" else "t"
        EQ[x] = max(-12, min(12, EQ[x] + (3 if k.isupper() else -3)))
    m.cmd("af", "set", "lavfi=[bass=g=%d,treble=g=%d],loudnorm" % (EQ["b"], EQ["t"]))
