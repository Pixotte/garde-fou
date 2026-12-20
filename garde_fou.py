"""garde-fou : refuse un commit Git qui abime un fichier texte sans le vouloir.

A lancer depuis l'interieur du depot a verifier :

  python garde_fou.py                 liste ce que les changements pas encore enregistres abimeraient
                                      (fichiers modifies et nouveaux fichiers non suivis) ; ne modifie rien
  python garde_fou.py --commit        verifie ce qui va partir dans le commit et le refuse si un fichier
                                      est abime (lance par le hook hooks/pre-commit)
  python garde_fou.py --reparer F...  remet dans les fichiers F l'encodage (UTF-16 -> UTF-8), les fins de
                                      ligne et le BOM de la version enregistree dans Git (ensuite : git add F...)

Ce qu'il refuse, en comparant chaque fichier texte a sa version enregistree (HEAD) :
  - fins de ligne changees : un fichier tout en LF passe en CRLF (ou l'inverse), ou se met a melanger
    les deux (Path.write_text et open().write de Python en mode texte sous Windows, sed -i de Git Bash) ;
  - BOM ajoute ou retire (Out-File / Set-Content -Encoding UTF8 de PowerShell 5.1 ajoutent un BOM) ;
  - caractere de controle invisible ajoute : un antislash de chemin Windows devenu retour arriere ou
    sonnerie (\\b, \\a) dans un script passe par un heredoc de Bash ou ecrit dans une chaine normale,
    ou retour chariot seul au milieu d'une ligne (un "\\r" de chemin) ;
  - accents casses ajoutes (une lettre accentuee devenue A tilde + un second signe : texte UTF-8 relu
    comme du Windows-1252 puis reecrit ; exemples jamais ecrits en clair ici, sinon ce fichier se
    signalerait lui-meme) ou caractere de remplacement U+FFFD ajoute ;
  - dans un .py, sequence d'echappement invalide ajoutee (un chemin "C:\\dossier" dans une chaine
    normale : avertissement a chaque lancement depuis Python 3.12, erreur prevue dans une version future) ;
  - fichier texte reecrit en UTF-16 (la redirection > et Out-File sans -Encoding de PowerShell 5.1) :
    Git le prend ensuite pour un binaire, ses changements ne se lisent plus et le texte devient illisible
    pour la plupart des outils. Un nouveau fichier en UTF-16 est refuse s'il porte une extension de texte.
Un nouveau fichier n'est verifie que pour les cinq derniers points (rien a quoi le comparer).

Contourner une fois, en connaissance de cause : git commit --no-verify.
Python 3.10 ou plus, bibliotheque standard seulement. Licence MIT, Pixotte (https://pixotte.fr).
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

BOM = b"\xef\xbb\xbf"
# Caracteres de controle hors tabulation et fins de ligne, et retour chariot seul (non suivi de \n)
CONTROLE = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|\r(?!\n)")
# A tilde (U+00C3) suivi d'un caractere que Windows-1252 donne au 2e octet d'une lettre accentuee
# UTF-8, ou a circonflexe + euro (debut d'une apostrophe ou d'un guillemet UTF-8 relu en Windows-1252).
# Ecrit avec des \u pour que ce fichier ne contienne pas lui-meme ce qu'il cherche.
_SECOND_OCTET = "\\u0080-\\u00bf\\u0152\\u0153\\u0160\\u0161\\u0178\\u017d\\u017e\\u0192\\u02c6\\u02dc" \
                "\\u2013\\u2014\\u2018-\\u201e\\u2020-\\u2022\\u2026\\u2030\\u2039\\u203a\\u20ac\\u2122"
ACCENTS_CASSES = re.compile("\\u00c3[" + _SECOND_OCTET + "]|\\u00e2\\u20ac")
# Extensions toujours traitees comme binaires (les autres le sont si un octet nul apparait au debut)
BINAIRES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".ico", ".bmp", ".tif", ".tiff", ".psd",
            ".ai", ".pdf", ".mp3", ".ogg", ".wav", ".flac", ".m4a", ".mp4", ".webm", ".mov", ".zip", ".7z",
            ".gz", ".tar", ".rar", ".jar", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".glb", ".fbx",
            ".blend", ".sf2", ".exe", ".dll", ".so", ".dylib", ".class", ".pyc", ".docx", ".xlsx", ".pptx",
            ".odt", ".sqlite", ".db", ".bin"}
# Extensions de texte : un NOUVEAU fichier en UTF-16 avec l'une d'elles est presque toujours un accident
# (un fichier modifie, lui, est refuse des qu'il etait en texte dans Git, quelle que soit son extension)
TEXTES = {".txt", ".md", ".markdown", ".rst", ".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".tsx",
          ".jsx", ".json", ".jsonc", ".html", ".htm", ".css", ".scss", ".less", ".xml", ".svg", ".yml", ".yaml",
          ".toml", ".ini", ".cfg", ".conf", ".csv", ".tsv", ".sh", ".bash", ".ps1", ".psm1", ".psd1", ".bat",
          ".cmd", ".sql", ".php", ".rb", ".go", ".rs", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs",
          ".vue", ".svelte", ".astro", ".lua", ".r", ".tex", ".env", ".gitignore", ".gitattributes",
          ".editorconfig"}
BOMS_UTF16 = (b"\xff\xfe", b"\xfe\xff")
UTF16 = "fichier reecrit en UTF-16"

GIT = None      # chemin de la commande git, fixe par main()
RACINE = None   # racine du depot verifie, fixee par main()

# Messages en UTF-8, comme les chemins qu'affiche Git (sinon un nom de fichier accentue sort illisible
# quand la sortie passe par Git, sous Windows)
for _flux in (sys.stdout, sys.stderr):
    if hasattr(_flux, "reconfigure"):
        _flux.reconfigure(encoding="utf-8", errors="replace")


def git(*args, entree=None, env=None, tolerer=False):
    """Lance git dans le depot ; arrete le programme avec le message de git en cas d'echec
    (ou rend None si tolerer)."""
    r = subprocess.run([GIT, *args], cwd=RACINE, input=entree, capture_output=True, env=env)
    if r.returncode:
        if tolerer:
            return None
        sys.exit(f"garde-fou : git {' '.join(args)} a echoue : {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout


def octets(chaine):
    return chaine.encode("utf-8", "surrogateescape")


def texte(donnees):
    return donnees.decode("utf-8", "surrogateescape")


def contenus(references, env=None):
    """Contenu de plusieurs objets Git (HEAD:chemin, :chemin, empreinte) en un seul appel ; None si absent."""
    if not references:
        return {}
    sortie = git("cat-file", "--batch", entree=b"".join(octets(r) + b"\n" for r in references), env=env)
    resultat, i = {}, 0
    for ref in references:
        fin = sortie.index(b"\n", i)
        entete = sortie[i:fin].split()
        if entete[-1] == b"missing":
            resultat[ref], i = None, fin + 1
            continue
        taille = int(entete[2])
        resultat[ref] = sortie[fin + 1:fin + 1 + taille]
        i = fin + 1 + taille + 1
    return resultat


def depart():
    """Ce a quoi comparer : HEAD, ou l'arbre vide si le depot n'a encore aucun commit."""
    if git("rev-parse", "--verify", "-q", "HEAD", tolerer=True) is not None:
        return "HEAD"
    return texte(git("hash-object", "-t", "tree", "--stdin", entree=b"")).strip()


def changements(commit, base):
    """(ancien chemin ou None si nouveau, chemin) des fichiers ajoutes, modifies ou renommes."""
    args = ["diff-index", "--cached"] if commit else ["diff-index"]
    brut = texte(git(*args, "--name-status", "-z", "--diff-filter=AMR", "-M", base)).split("\0")
    brut, liste, i = [b for b in brut if b], [], 0
    while i < len(brut):
        etat = brut[i]
        if etat.startswith("R"):
            liste.append((brut[i + 1], brut[i + 2]))
            i += 3
        else:
            liste.append((brut[i + 1] if etat == "M" else None, brut[i + 1]))
            i += 2
    if not commit:      # copie de travail : aussi les nouveaux fichiers pas encore suivis
        nouveaux = texte(git("ls-files", "--others", "--exclude-standard", "-z")).split("\0")
        liste += [(None, n) for n in nouveaux if n]
    return liste


def contenus_de_travail(chemins):
    """Pour chaque fichier de la copie de travail, le contenu que `git add` enregistrerait : Git y applique
    sa conversion des fins de ligne (core.autocrlf, .gitattributes) et ses filtres. Les objets calcules
    vont dans un dossier temporaire, le depot n'est pas modifie. None pour un fichier absent, un lien
    symbolique ou un sous-module."""
    resultat = dict.fromkeys(chemins)
    fichiers = [c for c in chemins if (RACINE / c).is_file() and not (RACINE / c).is_symlink()]
    if not fichiers:
        return resultat
    objets = RACINE / texte(git("rev-parse", "--git-path", "objects")).strip()
    with tempfile.TemporaryDirectory(prefix="garde-fou-", ignore_cleanup_errors=True) as dossier:
        env = dict(os.environ, GIT_OBJECT_DIRECTORY=dossier, GIT_ALTERNATE_OBJECT_DIRECTORIES=str(objets))
        sortie = git("hash-object", "-w", "--stdin-paths", entree=b"".join(octets(c) + b"\n" for c in fichiers),
                     env=env, tolerer=True)
        if sortie is None:      # un filtre du depot a echoue : on compare les octets tels quels
            for c in fichiers:
                resultat[c] = (RACINE / c).read_bytes()
            return resultat
        empreintes = texte(sortie).split()
        lus = contenus(empreintes, env=env)
        for c, e in zip(fichiers, empreintes):
            resultat[c] = lus[e]
    return resultat


def fins(donnees):
    crlf = donnees.count(b"\r\n")
    return crlf, donnees.count(b"\n") - crlf


def style(crlf, lf):
    if crlf and lf:
        return "melange"
    return "CRLF" if crlf else "LF" if lf else None


def binaire(*versions):
    """Un octet nul dans les 8000 premiers octets d'une des versions : fichier binaire (ou UTF-16)."""
    return any(v and b"\0" in v[:8000] for v in versions)


def utf16(donnees):
    """Texte en UTF-16 : BOM UTF-16 en tete, ou (sans BOM) un octet nul sur deux, toujours du meme cote,
    dans le debut du fichier (le cas du texte latin, ou chaque lettre tient en un octet + un nul)."""
    if not donnees:
        return False
    if donnees.startswith(BOMS_UTF16):
        return True
    debut = donnees[:4000]
    if len(debut) < 8:
        return False
    pairs, impairs = debut[0::2], debut[1::2]
    return ((impairs.count(0) > 0.6 * len(impairs) and pairs.count(0) < 0.05 * len(pairs))
            or (pairs.count(0) > 0.6 * len(pairs) and impairs.count(0) < 0.05 * len(impairs)))


def depuis_utf16(donnees):
    """Le texte d'un fichier UTF-16 (BOM lu s'il y en a un, sinon le cote des octets nuls), en UTF-8."""
    if donnees.startswith(b"\xff\xfe"):
        return donnees[2:].decode("utf-16-le").encode("utf-8")
    if donnees.startswith(b"\xfe\xff"):
        return donnees[2:].decode("utf-16-be").encode("utf-8")
    petit_boutiste = donnees[1::2].count(0) > donnees[0::2].count(0)
    return donnees.decode("utf-16-le" if petit_boutiste else "utf-16-be").encode("utf-8")


def lignes_de(donnees, motif, en_texte=False):
    """Numeros de ligne (les 5 premiers) ou le motif apparait."""
    lignes = donnees.decode("utf-8", "replace").split("\n") if en_texte else donnees.split(b"\n")
    trouve = [str(n) for n, l in enumerate(lignes, 1) if motif.search(l)]
    return ", ".join(trouve[:5]) + (" ..." if len(trouve) > 5 else "")


def echappements(donnees):
    """Lignes des sequences d'echappement invalides d'un script Python ; rien si le script ne se compile pas
    (ce garde-fou n'est pas un verificateur de code). Python 3.12 et plus : SyntaxWarning ; avant :
    DeprecationWarning."""
    with warnings.catch_warnings(record=True) as vus:
        warnings.simplefilter("always")
        try:
            compile(donnees, "x.py", "exec", dont_inherit=True)
        except Exception:
            return []
    return [str(w.lineno) for w in vus
            if issubclass(w.category, (SyntaxWarning, DeprecationWarning)) and "escape" in str(w.message)]


def defauts(chemin, avant, apres):
    """Liste des defauts introduits dans `apres` par rapport a `avant` (None = nouveau fichier)."""
    trouves = []
    if chemin.endswith(".py"):
        lignes = echappements(apres)
        if len(lignes) > len(echappements(avant) if avant else []):
            trouves.append(f"sequence d'echappement invalide dans une chaine Python (ligne {', '.join(lignes[:5])}) :"
                           " doubler l'antislash, ou r\"...\"")
    if avant is not None:
        s_avant, s_apres = style(*fins(avant)), style(*fins(apres))
        if s_avant in ("LF", "CRLF") and s_apres not in (s_avant, None):
            crlf, lf = fins(apres)
            trouves.append(f"fins de ligne changees : {s_avant} dans Git, maintenant {s_apres}"
                           f" ({crlf} CRLF, {lf} LF)")
        if avant.startswith(BOM) != apres.startswith(BOM):
            trouves.append("BOM " + ("ajoute" if apres.startswith(BOM) else "retire") + " en tete du fichier")
    reference = avant or b""
    if len(CONTROLE.findall(apres)) > len(CONTROLE.findall(reference)):
        trouves.append(f"caractere de controle invisible ajoute (ligne {lignes_de(apres, CONTROLE)})")
    t_avant, t_apres = reference.decode("utf-8", "replace"), apres.decode("utf-8", "replace")
    if len(ACCENTS_CASSES.findall(t_apres)) > len(ACCENTS_CASSES.findall(t_avant)):
        trouves.append("accents casses ajoutes, lettre accentuee devenue deux signes"
                       f" (ligne {lignes_de(apres, ACCENTS_CASSES, True)})")
    if t_apres.count("\ufffd") > t_avant.count("\ufffd"):
        trouves.append("caractere de remplacement U+FFFD ajoute (texte illisible ou mal decode)")
    return trouves


def verifier(commit):
    """(nombre de fichiers changes, liste de (chemin, defaut))."""
    base = depart()
    liste = changements(commit, base)
    nombre = len(liste)
    liste = [(a, c) for a, c in liste if Path(c).suffix.lower() not in BINAIRES]
    avants = contenus([f"{base}:{a}" for a, _ in liste if a])
    if commit:
        index = contenus([f":{c}" for _, c in liste])
        apres_de = {c: index[f":{c}"] for _, c in liste}
    else:
        apres_de = contenus_de_travail([c for _, c in liste])
    problemes = []
    for ancien, chemin in liste:
        avant = avants.get(f"{base}:{ancien}") if ancien else None
        apres = apres_de.get(chemin)
        if apres is None:
            continue
        if utf16(apres) and (not binaire(avant) if avant is not None else Path(chemin).suffix.lower() in TEXTES):
            problemes.append((chemin, f"{UTF16} (souvent la redirection > ou Out-File de PowerShell 5.1) :"
                                      " Git le prendrait pour un binaire"))
            continue
        if binaire(avant, apres):
            continue
        for d in defauts(chemin, avant, apres):
            problemes.append((chemin, d))
    return nombre, problemes


def commande():
    """La commande qui lance ce script, a recopier depuis le dossier courant."""
    script = Path(__file__).resolve()
    try:
        script = Path(os.path.relpath(script))
    except ValueError:      # Windows : script sur un autre disque que le dossier courant
        pass
    nom = script.as_posix()
    python = Path(sys.executable).stem or "python"
    return f'{python} "{nom}"' if " " in nom else f"{python} {nom}"


def reparer(chemins):
    for nom in chemins:
        fichier = Path(nom)
        if not fichier.is_absolute() and not fichier.exists():
            fichier = RACINE / nom          # chemin donne depuis la racine du depot
        fichier = fichier.resolve()
        try:
            rel = fichier.relative_to(RACINE).as_posix()
        except ValueError:
            print(f"{nom} : hors du depot {RACINE}.")
            continue
        if not fichier.is_file():
            print(f"{rel} : fichier introuvable.")
            continue
        avant = contenus([f"HEAD:{rel}"])[f"HEAD:{rel}"]
        donnees = original = fichier.read_bytes()
        converti = utf16(donnees) and (avant is None or not binaire(avant))
        if converti:
            try:
                donnees = depuis_utf16(donnees)
            except UnicodeDecodeError:
                print(f"{rel} : semble en UTF-16 mais ne se decode pas : a reprendre a la main.")
                continue
        if avant is None:
            if converti:
                fichier.write_bytes(donnees)
                print(f"{rel} : UTF-16 remis en UTF-8 (nouveau fichier, sans BOM).")
            else:
                print(f"{rel} : pas de version dans Git, rien a quoi revenir.")
            continue
        s_avant = style(*fins(avant))
        corps = donnees[len(BOM):] if donnees.startswith(BOM) else donnees
        if s_avant in ("LF", "CRLF"):
            corps = corps.replace(b"\r\n", b"\n")
            if s_avant == "CRLF":
                corps = corps.replace(b"\n", b"\r\n")
        nouveau = (BOM if avant.startswith(BOM) else b"") + corps
        if nouveau == original:
            print(f"{rel} : deja comme dans Git (fins de ligne {s_avant}, BOM "
                  f"{'oui' if avant.startswith(BOM) else 'non'}).")
            continue
        fichier.write_bytes(nouveau)
        print(f"{rel} : {'UTF-16 remis en UTF-8, ' if converti else ''}fins de ligne {s_avant} et BOM remis"
              " comme dans Git.")
        for d in defauts(rel, avant, nouveau):
            print(f"   reste a corriger a la main : {d}")
    print("Ensuite : git add <fichiers>, puis relancer le commit.")


def main():
    global GIT, RACINE
    p = argparse.ArgumentParser(description="Refuse un commit Git qui abime un fichier texte (fins de ligne, BOM,"
                                            " caracteres invisibles, accents casses, echappements Python,"
                                            " passage en UTF-16).")
    p.add_argument("--commit", action="store_true", help="verifier ce qui va partir dans le commit (hook Git)")
    p.add_argument("--reparer", nargs="+", metavar="FICHIER",
                   help="remettre encodage (UTF-16 -> UTF-8), fins de ligne et BOM comme dans la version enregistree")
    a = p.parse_args()
    GIT = shutil.which("git")
    if not GIT:
        sys.exit("garde-fou : commande git introuvable (Git n'est pas installe, ou pas dans le PATH).")
    r = subprocess.run([GIT, "rev-parse", "--show-toplevel"], capture_output=True)
    if r.returncode:
        sys.exit("garde-fou : pas de depot Git ici. Lancer la commande depuis l'interieur du depot a verifier.")
    RACINE = Path(texte(r.stdout).strip()).resolve()
    if a.reparer:
        reparer(a.reparer)
        return
    nombre, problemes = verifier(a.commit)
    if not problemes:
        if not a.commit:
            print(f"garde-fou : {nombre} fichier(s) modifie(s), aucun abime.")
        return
    sortie = sys.stderr if a.commit else sys.stdout
    print("\nGARDE-FOU : commit refuse, des fichiers semblent abimes par une retouche."
          if a.commit else "\nGARDE-FOU : fichiers abimes (pas encore enregistres).", file=sortie)
    for chemin, d in problemes:
        print(f"  - {chemin} : {d}", file=sortie)
    reparables = ("fins de ligne", "BOM", UTF16)
    a_reparer = sorted({c for c, d in problemes if d.startswith(reparables)})
    if a_reparer:
        print(f"\nRemettre l'encodage, les fins de ligne et le BOM de la version enregistree :\n  {commande()} --reparer "
              + " ".join(f'"{c}"' if " " in c else c for c in a_reparer)
              + "\n  puis git add de ces fichiers.", file=sortie)
    if any(not d.startswith(reparables) for _, d in problemes):
        print("Caracteres invisibles, accents casses ou antislash : corriger a la main les lignes indiquees"
              " (comparer avec git show HEAD:<fichier>).", file=sortie)
    if a.commit:
        print("Enregistrer quand meme, en connaissance de cause : git commit --no-verify", file=sortie)
    sys.exit(1)


if __name__ == "__main__":
    main()
