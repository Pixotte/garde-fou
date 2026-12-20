"""Essai du garde-fou, en une commande : python essai.py

Cree un depot Git temporaire, y enregistre des fichiers propres (un en LF, un en CRLF, un avec BOM,
un script Python, un binaire), puis les abime d'une facon a la fois et verifie que le garde-fou refuse
chaque commit. Verifie aussi qu'un changement propre passe, que --reparer remet fins de ligne et BOM,
que le hook bloque un vrai `git commit`, et qu'avec core.autocrlf=true une copie de travail en CRLF
n'est pas prise pour un accident. Rien n'est ecrit hors du dossier temporaire, efface a la fin.

Les exemples d'accents casses et de caracteres invisibles sont fabriques par le code, jamais ecrits
en clair : sinon le garde-fou signalerait ce fichier lui-meme.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
GARDE = ICI / "garde_fou.py"
HOOK = ICI / "hooks" / "pre-commit"
BOM = b"\xef\xbb\xbf"
E_AIGU = "\u00e9"
E_GRAVE = "\u00e8"
CASSE = E_AIGU.encode("utf-8").decode("cp1252")     # e accent aigu relu comme du Windows-1252

PROPRES = {
    "lf.txt": f"Premiere ligne\nCaf{E_AIGU} du matin\nDerniere ligne\n".encode("utf-8"),
    "crlf.txt": b"un\r\ndeux\r\ntrois\r\n",
    "bom.txt": BOM + f"Fen{E_AIGU}tre\nEnregistr{E_AIGU} avec BOM\n".encode("utf-8"),
    "script.py": b'chemin = r"C:\\dossier\\nouveau"\nprint(chemin)\n',
    "donnees.bin": b"\x00\x01\x02\r\n\x08binaire\x00",
}
NOUVEAUX = ("nouveau.txt", "registre.reg")     # fichiers crees par certains essais, retires avant le suivant


def en_utf16(donnees, bom=True):
    """Le meme texte reecrit en UTF-16 petit-boutiste, comme Out-File ou > de PowerShell 5.1."""
    return (b"\xff\xfe" if bom else b"") + donnees.decode("utf-8").encode("utf-16-le")

# (ce qui arrive, fichier, comment l'abimer, morceau attendu dans le message de refus)
ACCIDENTS = [
    ("fins de ligne LF passees en CRLF", "lf.txt",
     lambda d: d.replace(b"\n", b"\r\n"), "fins de ligne changees : LF dans Git, maintenant CRLF"),
    ("fins de ligne CRLF passees en LF", "crlf.txt",
     lambda d: d.replace(b"\r\n", b"\n"), "fins de ligne changees : CRLF dans Git, maintenant LF"),
    ("fins de ligne melangees (une ligne CRLF dans un fichier LF)", "lf.txt",
     lambda d: d + b"ajout\r\n", "maintenant melange"),
    ("fins de ligne melangees (une ligne LF dans un fichier CRLF)", "crlf.txt",
     lambda d: d + b"ajout\n", "maintenant melange"),
    ("BOM ajoute", "lf.txt", lambda d: BOM + d, "BOM ajoute"),
    ("BOM retire", "bom.txt", lambda d: d[len(BOM):], "BOM retire"),
    ("retour arriere ajoute (un chemin C:\\bureau dont le \\b est devenu un caractere)", "lf.txt",
     lambda d: d + b"C:\x08ureau\n", "caractere de controle invisible"),
    ("retour chariot seul ajoute au milieu d'une ligne", "lf.txt",
     lambda d: d + b"avant\rapres\n", "caractere de controle invisible"),
    ("accents casses ajoutes (UTF-8 relu comme du Windows-1252)", "lf.txt",
     lambda d: d + f"Caf{CASSE}\n".encode("utf-8"), "accents casses"),
    ("caractere de remplacement U+FFFD ajoute", "lf.txt",
     lambda d: d + "Caf\ufffd\n".encode("utf-8"), "U+FFFD"),
    ("sequence d'echappement invalide ajoutee dans un .py (\"C:\\dossier\")", "script.py",
     lambda d: d + b'autre = "C:\\dossier"\n', "sequence d'echappement invalide"),
    ("nouveau fichier avec un caractere de controle", "nouveau.txt",
     lambda d: b"sonnerie \x07 ici\n", "caractere de controle invisible"),
    ("nouveau fichier avec des accents casses", "nouveau.txt",
     lambda d: f"Fen{CASSE}tre\n".encode("utf-8"), "accents casses"),
    ("fichier texte reecrit en UTF-16 avec BOM (Out-File de PowerShell 5.1)", "lf.txt",
     lambda d: en_utf16(d), "fichier reecrit en UTF-16"),
    ("fichier texte reecrit en UTF-16 sans BOM", "crlf.txt",
     lambda d: en_utf16(d, bom=False), "fichier reecrit en UTF-16"),
    ("nouveau fichier texte en UTF-16 (> de PowerShell 5.1)", "nouveau.txt",
     lambda d: en_utf16(f"Cr{E_AIGU}{E_AIGU} par une redirection\r\n".encode("utf-8")), "fichier reecrit en UTF-16"),
]

resultats = []

for _flux in (sys.stdout, sys.stderr):
    if hasattr(_flux, "reconfigure"):
        _flux.reconfigure(encoding="utf-8", errors="replace")


def noter(ok, description, detail=""):
    resultats.append(ok)
    print(("ok     " if ok else "ECHEC  ") + description)
    if not ok and detail.strip():
        print("       " + detail.strip().replace("\n", "\n       "))


def git(depot, *args):
    r = subprocess.run(["git", *args], cwd=depot, capture_output=True)
    if r.returncode:
        sys.exit(f"essai : git {' '.join(args)} a echoue : {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout


def commit(depot, message):
    """Un vrai `git commit`, qui passe par le hook ; rend (accepte ?, sortie d'erreur)."""
    r = subprocess.run(["git", "commit", "-q", "-m", message], cwd=depot, capture_output=True)
    return r.returncode == 0, r.stderr.decode("utf-8", "replace")


def garde(depot, *args):
    """Lance le garde-fou dans le depot ; rend (code de sortie, sortie standard + erreur)."""
    r = subprocess.run([sys.executable, str(GARDE), *args], cwd=depot, capture_output=True)
    return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")


def nouveau_depot(dossier, autocrlf):
    dossier.mkdir()
    git(dossier, "init", "-q")
    for cle, valeur in (("user.name", "Essai"), ("user.email", "essai@example.invalid"),
                        ("core.autocrlf", autocrlf), ("core.safecrlf", "false"), ("commit.gpgsign", "false"),
                        ("core.hooksPath", HOOK.parent.as_posix())):
        git(dossier, "config", cle, valeur)
    return dossier


def ecrire(depot, fichiers):
    for nom, donnees in fichiers.items():
        (depot / nom).write_bytes(donnees)


def restaurer(depot):
    """Remet les fichiers propres et retire les fichiers ajoutes par un essai (copie de travail et index)."""
    ecrire(depot, PROPRES)
    for nom in NOUVEAUX:
        if (depot / nom).exists():
            (depot / nom).unlink()
    git(depot, "add", "-A")


def preparer_environnement():
    """Rend l'essai independant des reglages Git de la machine (core.autocrlf, hooks, signature...)."""
    for variable in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        os.environ.pop(variable, None)
    os.environ["GIT_CONFIG_NOSYSTEM"] = "1"
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull      # Git 2.32 et plus ; avant, la config du depot suffit
    os.environ["GARDE_FOU_PYTHON"] = Path(sys.executable).as_posix()     # le hook prend ce Python-ci


def essais_depot_normal(depot):
    # 1. Depot sans aucun commit : la copie de travail se verifie, le premier commit passe par le hook.
    ecrire(depot, PROPRES)
    code, sortie = garde(depot)
    noter(code == 0 and "aucun abime" in sortie, "depot vide : la copie de travail propre est acceptee", sortie)
    git(depot, "add", "-A")
    accepte, erreur = commit(depot, "fichiers propres")
    noter(accepte, "premier commit (fichiers propres) accepte par le hook", erreur)

    # 2. Chaque accident, seul, dans ce qui va partir au commit.
    for description, nom, abimer, attendu in ACCIDENTS:
        restaurer(depot)
        (depot / nom).write_bytes(abimer(PROPRES.get(nom, b"")))
        git(depot, "add", "-A")
        code, sortie = garde(depot, "--commit")
        noter(code == 1 and attendu in sortie and f"{nom} :" in sortie, f"refuse : {description}", sortie)

    # 3. Un changement propre passe : lignes ajoutees avec les bonnes fins de ligne, accents en UTF-8,
    #    binaire modifie (jamais verifie), nouveau fichier propre.
    restaurer(depot)
    propre = {
        "lf.txt": PROPRES["lf.txt"] + f"Deuxi{E_GRAVE}me caf{E_AIGU}\n".encode("utf-8"),
        "crlf.txt": PROPRES["crlf.txt"] + b"quatre\r\n",
        "bom.txt": PROPRES["bom.txt"] + b"encore une ligne\n",
        "script.py": PROPRES["script.py"] + b'autre = "C:\\\\autre"\n',
        "donnees.bin": PROPRES["donnees.bin"] + b"\x07\rplus\x00",
        "nouveau.txt": f"Nouveau fichier, accents corrects : {E_AIGU}{E_GRAVE}\n".encode("utf-8"),
        # un export du registre de Windows est en UTF-16 par nature : extension inconnue, jamais refuse
        "registre.reg": en_utf16(b"Windows Registry Editor Version 5.00\r\n"),
    }
    ecrire(depot, propre)
    git(depot, "add", "-A")
    code, sortie = garde(depot, "--commit")
    noter(code == 0 and not sortie.strip(),
          "accepte : changement propre (texte, accents, binaire, nouveau fichier, .reg en UTF-16)", sortie)

    # 4. Sans --commit : la copie de travail, meme pas encore ajoutee a l'index.
    restaurer(depot)
    (depot / "lf.txt").write_bytes(PROPRES["lf.txt"].replace(b"\n", b"\r\n"))
    code, sortie = garde(depot)
    noter(code == 1 and "lf.txt : fins de ligne changees" in sortie,
          "copie de travail : fichier abime signale avant meme git add", sortie)

    # 5. --reparer remet fins de ligne et BOM, et garde le contenu ajoute.
    restaurer(depot)
    ecrire(depot, {
        "lf.txt": BOM + (PROPRES["lf.txt"] + b"ajout\n").replace(b"\n", b"\r\n"),
        "crlf.txt": PROPRES["crlf.txt"].replace(b"\r\n", b"\n"),
        "bom.txt": PROPRES["bom.txt"][len(BOM):],
    })
    code, sortie = garde(depot, "--reparer", "lf.txt", "crlf.txt", "bom.txt")
    attendus = {"lf.txt": PROPRES["lf.txt"] + b"ajout\n", "crlf.txt": PROPRES["crlf.txt"],
                "bom.txt": PROPRES["bom.txt"]}
    faux = [nom for nom, donnees in attendus.items() if (depot / nom).read_bytes() != donnees]
    noter(code == 0 and not faux, "--reparer : fins de ligne et BOM remis, ligne ajoutee gardee",
          f"fichiers encore differents : {faux}\n{sortie}")
    git(depot, "add", "-A")
    code, sortie = garde(depot, "--commit")
    noter(code == 0, "apres --reparer et git add : le commit passe", sortie)

    # 5 bis. --reparer remet en UTF-8 un fichier passe en UTF-16 (fins de ligne de Git gardees) et un nouveau.
    restaurer(depot)
    ecrire(depot, {"crlf.txt": en_utf16(PROPRES["crlf.txt"] + b"cinq\r\n"),
                   "nouveau.txt": en_utf16(f"Nouveau {E_AIGU}\r\n".encode("utf-8"))})
    code, sortie = garde(depot, "--reparer", "crlf.txt", "nouveau.txt")
    attendus = {"crlf.txt": PROPRES["crlf.txt"] + b"cinq\r\n", "nouveau.txt": f"Nouveau {E_AIGU}\r\n".encode("utf-8")}
    faux = [nom for nom, donnees in attendus.items() if (depot / nom).read_bytes() != donnees]
    noter(code == 0 and not faux, "--reparer : UTF-16 remis en UTF-8 (fichier suivi et nouveau fichier)",
          f"fichiers encore differents : {faux}\n{sortie}")
    git(depot, "add", "-A")
    code, sortie = garde(depot, "--commit")
    noter(code == 0, "apres --reparer de l'UTF-16 et git add : le commit passe", sortie)

    # 6. Le hook branche par core.hooksPath bloque un vrai `git commit`, puis laisse passer un commit propre.
    if os.name != "nt" and not os.access(HOOK, os.X_OK):
        noter(False, "hook : hooks/pre-commit n'est pas executable (chmod +x hooks/pre-commit)")
        return
    restaurer(depot)
    avant = git(depot, "rev-parse", "HEAD")
    (depot / "crlf.txt").write_bytes(PROPRES["crlf.txt"].replace(b"\r\n", b"\n"))
    git(depot, "add", "-A")
    accepte, erreur = commit(depot, "fins de ligne abimees")
    noter(not accepte and "GARDE-FOU" in erreur and git(depot, "rev-parse", "HEAD") == avant,
          "hook : un vrai git commit d'un fichier abime est refuse", erreur)
    restaurer(depot)
    ecrire(depot, propre)
    git(depot, "add", "-A")
    accepte, erreur = commit(depot, "changement propre")
    noter(accepte and git(depot, "rev-parse", "HEAD") != avant, "hook : un vrai git commit propre est accepte",
          erreur)


def essais_autocrlf(depot):
    # Avec core.autocrlf=true (reglage courant de Git pour Windows), Git enregistre en LF et extrait en
    # CRLF : une copie de travail en CRLF est normale, pas un accident.
    ecrire(depot, {"lf.txt": PROPRES["lf.txt"]})
    git(depot, "add", "-A")
    accepte, erreur = commit(depot, "fichier en LF")
    (depot / "lf.txt").write_bytes((PROPRES["lf.txt"] + b"ajout\n").replace(b"\n", b"\r\n"))
    code, sortie = garde(depot)
    noter(accepte and code == 0 and "aucun abime" in sortie,
          "core.autocrlf=true : copie de travail en CRLF, aucune fausse alerte", erreur + sortie)
    git(depot, "add", "-A")
    code, sortie = garde(depot, "--commit")
    noter(code == 0, "core.autocrlf=true : le commit (normalise en LF par Git) passe", sortie)


def main():
    if sys.version_info < (3, 10):
        sys.exit("essai : Python 3.10 ou plus est necessaire.")
    if not shutil.which("git"):
        sys.exit("essai : commande git introuvable.")
    preparer_environnement()
    print("garde-fou : essai dans un depot Git temporaire\n")
    with tempfile.TemporaryDirectory(prefix="garde-fou-essai-", ignore_cleanup_errors=True) as dossier:
        essais_depot_normal(nouveau_depot(Path(dossier) / "depot", "false"))
        essais_autocrlf(nouveau_depot(Path(dossier) / "depot-autocrlf", "true"))
    reussis = sum(resultats)
    print(f"\n{reussis}/{len(resultats)} essais reussis")
    sys.exit(0 if reussis == len(resultats) else 1)


if __name__ == "__main__":
    main()
