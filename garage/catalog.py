"""Καύσιμα, εργασίες και προτεινόμενα διαστήματα. Τα διαστήματα είναι ΜΟΝΟ πρόταση: ισχύει ό,τι πει ο μηχανικός."""
KINDS = {"car": "Αυτοκίνητο", "moto": "Μηχανάκι"}

# οικογένεια -> (όνομα, μονάδα, προϊόντα)
FUELS = {
    "petrol": ("Βενζίνη", "L", ["Αμόλυβδη 95", "Αμόλυβδη 98", "Αμόλυβδη 100"]),
    "diesel": ("Diesel", "L", ["Diesel", "Diesel ενισχυμένο"]),
    "lpg": ("Υγραέριο (LPG)", "L", ["Υγραέριο (LPG)"]),
    "cng": ("Φυσικό αέριο (CNG)", "kg", ["Φυσικό αέριο (CNG)"]),
    "hydrogen": ("Υδρογόνο", "kg", ["Υδρογόνο"]),
    "electric": ("Ρεύμα", "kWh", ["Σπίτι", "Δημόσιος φορτιστής", "Ταχυφορτιστής"]),
}
GROUPS = {"fuel": "Καύσιμα", "service": "Service", "legal": "Χαρτιά", "other": "Άλλα"}

BOTH, CAR, MOTO = ("car", "moto"), ("car",), ("moto",)
# κωδικός: (όνομα, ομάδα, είδη, {είδος: (κάθε χλμ, κάθε μήνες)})
ITEMS = {
    "oil": ("Λάδια και φίλτρο λαδιού", "service", BOTH, {"car": (15000, 12), "moto": (6000, 12)}),
    "air_filter": ("Φίλτρο αέρα", "service", BOTH, {"car": (30000, 24), "moto": (12000, 24)}),
    "cabin_filter": ("Φίλτρο καμπίνας", "service", CAR, {"car": (15000, 12)}),
    "fuel_filter": ("Φίλτρο καυσίμου", "service", BOTH, {"car": (60000, 48)}),
    "lpg_service": ("Service υγραερίου", "service", CAR, {"car": (15000, 12)}),
    "spark": ("Μπουζί", "service", BOTH, {"car": (60000, 48), "moto": (12000, None)}),
    "timing": ("Ιμάντας χρονισμού", "service", CAR, {"car": (100000, 72)}),
    "chain": ("Αλυσίδα και γρανάζια", "service", MOTO, {"moto": (20000, None)}),
    "belt": ("Ιμάντας κίνησης / ράουλα", "service", MOTO, {"moto": (20000, None)}),
    "valves": ("Ρύθμιση βαλβίδων", "service", MOTO, {"moto": (24000, None)}),
    "fork_oil": ("Λάδια πιρουνιού", "service", MOTO, {"moto": (20000, 24)}),
    "pads": ("Τακάκια", "service", BOTH, {}),
    "discs": ("Δισκόπλακες", "service", BOTH, {}),
    "brake_fluid": ("Υγρά φρένων", "service", BOTH, {"car": (None, 24), "moto": (None, 24)}),
    "coolant": ("Αντιψυκτικό", "service", BOTH, {"car": (None, 48), "moto": (None, 36)}),
    "gear_oil": ("Βαλβολίνες / λάδια κιβωτίου", "service", BOTH, {"car": (60000, None), "moto": (12000, None)}),
    "clutch": ("Συμπλέκτης", "service", BOTH, {}),
    "battery": ("Μπαταρία", "service", BOTH, {"car": (None, 60), "moto": (None, 48)}),
    "ac": ("Κλιματισμός", "service", CAR, {"car": (None, 24)}),
    "tyres_new": ("Νέα ελαστικά", "service", BOTH, {"car": (40000, 72), "moto": (12000, 60)}),
    "tyres_swap": ("Αλλαγή χειμερινών / θερινών", "service", CAR, {"car": (None, 6)}),
    "alignment": ("Ευθυγράμμιση / ζυγοστάθμιση", "service", CAR, {"car": (20000, None)}),
    "kteo": ("ΚΤΕΟ", "legal", BOTH, {"car": (None, 24), "moto": (None, 24)}),
    "kek": ("Κάρτα καυσαερίων", "legal", CAR, {"car": (None, 12)}),
    "tax": ("Τέλη κυκλοφορίας", "legal", BOTH, {"car": (None, 12), "moto": (None, 12)}),
    "insurance": ("Ασφάλεια", "legal", BOTH, {"car": (None, 12), "moto": (None, 12)}),
    "road": ("Οδική βοήθεια", "legal", BOTH, {"car": (None, 12), "moto": (None, 12)}),
    "licence": ("Δίπλωμα οδήγησης", "legal", BOTH, {}),
    "adblue": ("AdBlue", "other", CAR, {}),
    "wash": ("Πλύσιμο", "other", BOTH, {}),
    "tolls": ("Διόδια", "other", BOTH, {}),
    "parking": ("Πάρκινγκ", "other", BOTH, {}),
    "fine": ("Κλήση", "other", BOTH, {}),
    "gear": ("Αξεσουάρ / εξοπλισμός", "other", BOTH, {}),
}
# Υπενθυμίσεις που μπαίνουν μόνες τους σε νέο όχημα
SEED = ("oil", "tyres_new", "kteo", "kek", "tax", "insurance")
DAYS_BEFORE = (30, 7, 1)
KM_BEFORE = {"car": 1000, "moto": 500}
COMBUSTION = {"petrol", "diesel", "lpg", "cng"}


def items_for(kind: str, group: str) -> list[tuple[str, str]]:
    return [(code, v[0]) for code, v in ITEMS.items() if v[1] == group and kind in v[2]]


def interval(code: str, kind: str) -> tuple[int | None, int | None]:
    return ITEMS[code][3].get(kind, (None, None)) if code in ITEMS else (None, None)
