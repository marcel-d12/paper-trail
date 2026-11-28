"""Invented names for people, companies, cities and streets.

Every pool here is made up for this test bed and built from syllables that do
not occur in the organisers' practice data, so a generated company can never
be mistaken for (or leak into) the real one. Which names a company gets
depends only on its seed.
"""

from __future__ import annotations

from random import Random

FIRST_NAMES = [
    "Adele", "Aldo", "Anselm", "Astrid", "Basil", "Beatrix", "Bodil", "Cecile", "Cosima", "Dagny", "Darius",
    "Dorian", "Edda", "Eamon", "Elias", "Elodie", "Emeric", "Fenna", "Fabian", "Flora", "Gideon", "Greta",
    "Gunnar", "Halvard", "Hedda", "Henrik", "Ilse", "Imre", "Isolde", "Ivo", "Jasper", "Joachim", "Josefa",
    "Katja", "Kasimir", "Lavinia", "Leander", "Liesel", "Lorenz", "Ludovic", "Magda", "Malin", "Marit",
    "Matthias", "Milan", "Nell", "Niklas", "Noemi", "Octavia", "Olwen", "Orla", "Otto", "Pascal", "Perrin",
    "Philippa", "Quirin", "Ragna", "Ramona", "Reinhold", "Rosalind", "Rufus", "Sabine", "Selma", "Severin",
    "Sibyl", "Stellan", "Tamsin", "Thea", "Tobias", "Ulrich", "Ursula", "Valentin", "Viola", "Wendelin",
    "Wilma", "Xenia", "Yannick", "Ysolde", "Zeno", "Zelda",
]

# Three surname families, none of which resembles an English place name.
_NORDIC_A = ["Alm", "Bjork", "Ceder", "Dahl", "Eker", "Falk", "Fors", "Gyllen", "Hed", "Jarl", "Kron", "Lager",
             "Lilje", "Malm", "Munk", "Oden", "Palm", "Rask", "Sjo", "Sund", "Tall", "Ulv", "Vinter", "Wahl",
             "Ytter", "Zetter", "Blom", "Fager", "Sten", "Wester"]
_NORDIC_B = ["quist", "strand", "berg", "holm", "gren", "lund", "stedt", "skog", "blad", "felt", "hjelm",
             "crona", "vall", "stam", "bom", "ander"]
_ITALIC_A = ["Bell", "Cast", "Mont", "Ross", "Marc", "Ferr", "Gall", "Lomb", "Pell", "Ricc", "Sart", "Vital",
             "Zan", "Card", "Benedett", "Coluc", "Fabr", "Guid", "Tomas", "Angel"]
_ITALIC_B = ["ini", "etti", "ello", "ano", "ucci", "aro", "one", "ardi", "esi", "oni"]
_BALKAN_A = ["Petr", "Dragan", "Stoj", "Milos", "Vuk", "Rad", "Jovan", "Mark", "Niko", "Pavl", "Zor", "Bogd",
             "Laz", "Sim", "Todor", "Vas", "Georg", "Dim", "Kost", "Anast"]
_BALKAN_B = ["ovic", "escu", "akis", "enko", "opoulos", "evski", "idis", "ulescu"]

_BRAND_A = ["Ak", "Bri", "Cal", "Dy", "Ev", "Fy", "Gal", "Hel", "Iri", "Ju", "Kal", "Lu", "Mo", "Nim", "Ory",
            "Pra", "Qua", "Ry", "Sol", "Tun", "Um", "Vy", "Wa", "Xy", "Yo", "Ze", "Ax", "Bo", "Cy", "Do", "El",
            "Fi", "Gy", "Ha", "Io", "Ky", "Li", "My", "No", "Op", "Py", "Ro", "Sy", "Ty", "Ul", "Vo"]
_BRAND_B = ["vex", "trona", "lix", "mera", "dyn", "zent", "quant", "nova", "tix", "lume", "sera", "kova",
            "ridia", "plex", "tera", "nexa", "vion", "stra", "mund", "corra", "lyte", "fera", "zio", "thos",
            "gen", "rion", "valis", "dexa", "morph", "sonic"]
_BRAND_MID = ["", "", "", "ra", "li", "to", "ne", "vi", "ka"]  # an optional middle syllable widens the space
LEGAL_FORMS = ["LLC", "Inc", "Ltd", "Corp", "LP", "Co"]

_CITY_A = ["Juniper", "Larch", "Sumac", "Yarrow", "Thistle", "Heron", "Osprey", "Kestrel", "Plover", "Marten",
           "Otter", "Lynx", "Tamarack", "Wren", "Bittern", "Curlew", "Gannet", "Hazel", "Mallow"]
_CITY_B = ["Rapids", "Junction", "Landing", "Hollow", "Prairie", "Bluff", "Ferry", "Springs", "Gap", "Flats",
           "Mesa", "Narrows", "Portage", "Commons"]
_STREET_A = ["Granite", "Slate", "Copper", "Cobalt", "Flint", "Basalt", "Quartz", "Mica", "Onyx", "Garnet",
             "Ferrous", "Pewter", "Gypsum", "Shale", "Zinc", "Nickel"]
_STREET_B = ["Street", "Parkway", "Boulevard", "Drive", "Way", "Terrace", "Row", "Court"]

# What a company in each theme makes, buys and sells. Used for product names, supplier trades and customers.
THEMES = [
    {"word": "Pumpworks", "products": ["Centrifugal pump", "Gear pump", "Dosing unit", "Impeller set", "Seal cartridge",
                                       "Booster station", "Drive coupling", "Control panel"],
     "goods": ["Forgings", "Gaskets", "Tubing", "Coatings", "Motors", "Controls", "Packaging", "Polymers",
               "Hardware", "Abrasives", "Lubricants", "Sensors", "Wire and Cable"],
     "customers": ["Waterworks", "Irrigation", "Dairy", "Brewing", "Process Plant", "Marine", "Utilities District",
                   "Paper Mill", "Agritech", "Foods"]},
    {"word": "Cycle Components", "products": ["Hub assembly", "Crankset", "Brake caliper", "Rim set", "Derailleur",
                                              "Seat post", "Chainring", "Wheel bearing kit"],
     "goods": ["Extrusions", "Tubing", "Anodising", "Rubber", "Hardware", "Carbon Fibre", "Packaging", "Lubricants",
               "Steel Stock", "Coatings", "Decals", "Springs", "Tooling"],
     "customers": ["Bikes", "Cycle Outfitters", "Mobility", "Sports Retail", "E-Bike Works", "Wheel Builders",
                   "Rental Fleet", "Courier Fleet", "Outdoor Supply", "Frame Shop"]},
    {"word": "Refrigeration", "products": ["Condensing unit", "Evaporator coil", "Display cabinet", "Cold room panel",
                                           "Compressor rack", "Controller module", "Door frame heater", "Fan deck"],
     "goods": ["Copper Tube", "Sheet Metal", "Insulation", "Refrigerants", "Compressors", "Controls", "Gaskets",
               "Hardware", "Glass", "Coatings", "Packaging", "Sensors", "Wire and Cable"],
     "customers": ["Markets", "Cold Storage", "Catering", "Butchers", "Florists", "Pharma Logistics", "Bakeries",
                   "Ice Rinks", "Food Halls", "Seafood"]},
    {"word": "Lighting Systems", "products": ["Track luminaire", "High-bay fixture", "Driver module", "Emergency pack",
                                              "Lens array", "Pole bracket", "Dimming controller", "Floodlight"],
     "goods": ["Diodes", "Extrusions", "Lens Glass", "Drivers", "Die Cast Alu", "Hardware", "Packaging", "Coatings",
               "Cable Harness", "Thermal Pads", "Plastics", "Sensors", "Printed Boards"],
     "customers": ["Stadium Works", "Retail Fitout", "Warehousing", "Municipal Works", "Hotels", "Airports",
                   "Car Parks", "Studios", "Schools Trust", "Hospital Group"]},
]
SERVICE_TRADES = [  # (trade word in the supplier name, ledger expense account)
    ("Haulage", "FREIGHT 001"), ("Forwarding", "FREIGHT 001"), ("Advisory", "PROF FEES 001"),
    ("Law Office", "PROF FEES 001"), ("Audit Partners", "PROF FEES 001"), ("Janitorial", "REPAIRS 001"),
    ("Plant Services", "REPAIRS 001"), ("Calibration", "REPAIRS 001"), ("Media", "MARKETING 001"),
    ("Trade Fairs", "MARKETING 001"), ("Power and Gas", "UTILITIES 001"), ("Telecom", "UTILITIES 001"),
    ("Office Supply", "OFFICE 001"), ("IT Services", "OFFICE 001"), ("Underwriters", "INSURANCE 001"),
    ("Recruitment", "PROF FEES 001"),
]
EQUIPMENT_TRADES = ["Machinery", "Robotics", "Presses", "Conveyors"]


def person_name(rng: Random) -> str:
    """One name in the shape the records use: first name, middle initial, surname."""
    family = rng.choice([(_NORDIC_A, _NORDIC_B), (_NORDIC_A, _NORDIC_B), (_ITALIC_A, _ITALIC_B), (_BALKAN_A, _BALKAN_B)])
    surname = rng.choice(family[0]) + rng.choice(family[1])
    return f"{rng.choice(FIRST_NAMES)} {rng.choice('ABCDEFGHJKLMNPRSTVW')}. {surname}"


def person_names(rng: Random, count: int, taken: set[str] | None = None) -> list[str]:
    """``count`` distinct names; surnames are unique too, so a surname identifies a person."""
    taken = taken if taken is not None else set()
    surnames = {name.split()[-1] for name in taken}
    out: list[str] = []
    while len(out) < count:
        name = person_name(rng)
        if name in taken or name.split()[-1] in surnames:
            continue
        taken.add(name)
        surnames.add(name.split()[-1])
        out.append(name)
    return out


def brand(rng: Random, taken: set[str]) -> str:
    """A made-up company stem such as 'Solvex' or 'Kalitrona' that no other company of this dataset uses."""
    while True:
        stem = rng.choice(_BRAND_A) + rng.choice(_BRAND_MID) + rng.choice(_BRAND_B)
        if stem not in taken:
            taken.add(stem)
            return stem


def cities(rng: Random, count: int) -> list[str]:
    out: list[str] = []
    while len(out) < count:
        city = f"{rng.choice(_CITY_A)} {rng.choice(_CITY_B)}"
        if city not in out:
            out.append(city)
    return out


def street(rng: Random) -> str:
    return f"{rng.randint(11, 9899)} {rng.choice(_STREET_A)} {rng.choice(_STREET_B)}"


def digits(rng: Random, count: int) -> str:
    return str(rng.randint(10 ** (count - 1), 10 ** count - 1))
