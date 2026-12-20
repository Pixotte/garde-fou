# garde-fou

Un hook Git `pre-commit` qui refuse un commit quand un fichier texte a été abîmé sans le vouloir : fins de ligne
changées, BOM ajouté ou retiré, caractère invisible, accents cassés, séquence d'échappement invalide dans un script
Python, texte réécrit en UTF-16. Ces dégâts se voient à peine dans un `git diff`, et ils cassent un script, une page
ou un fichier de configuration.

Après cette page, vous saurez si vos changements en cours abîment déjà un fichier, et vous pourrez bloquer ces
accidents avant qu'ils entrent dans l'historique. Python 3.10 ou plus, bibliothèque standard seulement ; Windows,
macOS et Linux.

À essayer tout de suite dans votre dépôt, sans rien installer :

```
cd mon-depot
python chemin/vers/garde_fou.py
```

Il liste ce que vos changements pas encore enregistrés abîmeraient, fichier par fichier, ou répond
`garde-fou : 12 fichier(s) modifie(s), aucun abime.` Il ne modifie rien.

La preuve que chaque accident est attrapé : `python essai.py` crée un dépôt Git temporaire, y abîme des fichiers
d'une façon à la fois et vérifie que le commit est refusé (puis efface le dépôt) :

```
ok     depot vide : la copie de travail propre est acceptee
ok     premier commit (fichiers propres) accepte par le hook
ok     refuse : fins de ligne LF passees en CRLF
ok     refuse : fins de ligne CRLF passees en LF
ok     refuse : fins de ligne melangees (une ligne CRLF dans un fichier LF)
ok     refuse : fins de ligne melangees (une ligne LF dans un fichier CRLF)
ok     refuse : BOM ajoute
ok     refuse : BOM retire
ok     refuse : retour arriere ajoute (un chemin C:\bureau dont le \b est devenu un caractere)
ok     refuse : retour chariot seul ajoute au milieu d'une ligne
ok     refuse : accents casses ajoutes (UTF-8 relu comme du Windows-1252)
ok     refuse : caractere de remplacement U+FFFD ajoute
ok     refuse : sequence d'echappement invalide ajoutee dans un .py ("C:\dossier")
ok     refuse : nouveau fichier avec un caractere de controle
ok     refuse : nouveau fichier avec des accents casses
ok     refuse : fichier texte reecrit en UTF-16 avec BOM (Out-File de PowerShell 5.1)
ok     refuse : fichier texte reecrit en UTF-16 sans BOM
ok     refuse : nouveau fichier texte en UTF-16 (> de PowerShell 5.1)
ok     accepte : changement propre (texte, accents, binaire, nouveau fichier, .reg en UTF-16)
ok     copie de travail : fichier abime signale avant meme git add
ok     --reparer : fins de ligne et BOM remis, ligne ajoutee gardee
ok     apres --reparer et git add : le commit passe
ok     --reparer : UTF-16 remis en UTF-8 (fichier suivi et nouveau fichier)
ok     apres --reparer de l'UTF-16 et git add : le commit passe
ok     hook : un vrai git commit d'un fichier abime est refuse
ok     hook : un vrai git commit propre est accepte
ok     core.autocrlf=true : copie de travail en CRLF, aucune fausse alerte
ok     core.autocrlf=true : le commit (normalise en LF par Git) passe

28/28 essais reussis
```

Un refus ressemble à ceci :

```
GARDE-FOU : commit refuse, des fichiers semblent abimes par une retouche.
  - outils/export.py : sequence d'echappement invalide dans une chaine Python (ligne 4) : doubler l'antislash, ou r"..."
  - src/style.css : fins de ligne changees : LF dans Git, maintenant CRLF (3 CRLF, 0 LF)
  - src/style.css : BOM ajoute en tete du fichier

Remettre l'encodage, les fins de ligne et le BOM de la version enregistree :
  python garde_fou.py --reparer src/style.css
  puis git add de ces fichiers.
Caracteres invisibles, accents casses ou antislash : corriger a la main les lignes indiquees (comparer avec git show HEAD:<fichier>).
Enregistrer quand meme, en connaissance de cause : git commit --no-verify
```

Les messages du programme sont écrits sans accents : ils restent lisibles dans n'importe quel terminal.

## Installer

**Option 1.** Copiez `garde_fou.py` et le dossier `hooks/` à la racine de votre dépôt, puis :

```
git config core.hooksPath hooks
```

Enregistrez `garde_fou.py` et `hooks/` dans le dépôt : chaque personne qui le clone n'a plus qu'à taper cette
commande une fois (Git n'active jamais un hook tout seul après un clone). `core.hooksPath` remplace le dossier
`.git/hooks` : si vous y avez déjà d'autres hooks, déplacez-les dans `hooks/` ou prenez l'option 2.

**Option 2.** Copiez `garde_fou.py` à la racine de votre dépôt et le hook dans `.git/hooks/` :

```
cp hooks/pre-commit .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```

(`chmod` seulement sous macOS et Linux ; sous Windows, la copie suffit.)

Le hook cherche `garde_fou.py` à côté du dossier `hooks/`, puis à la racine du dépôt. Il lance le Python indiqué par
la variable d'environnement `GARDE_FOU_PYTHON` si elle existe, sinon `python3`, `python`, puis `py -3`. Il est écrit
en `sh` et marche aussi avec Git pour Windows, qui fournit ce `sh`. Sous macOS et Linux, si Git dit que le hook est
ignoré : `chmod +x hooks/pre-commit`.

## Ce qu'il refuse

Chaque fichier texte qui part dans le commit est comparé à sa version enregistrée (`HEAD`). Seul ce qui est ajouté
compte : un défaut déjà présent dans `HEAD` ne bloque pas.

| Accident | Cause habituelle |
|---|---|
| Fins de ligne changées (LF devenu CRLF, ou l'inverse) ou mélangées | `Path.write_text()` ou `open(f, "w")` de Python sous Windows, qui écrivent des CRLF ; `sed -i` de Git Bash, qui peut retirer les CR ; un éditeur réglé sur l'autre fin de ligne |
| BOM ajouté ou retiré en tête du fichier | `Set-Content -Encoding UTF8` et `Out-File -Encoding UTF8` de PowerShell 5.1, qui ajoutent toujours un BOM ; un outil qui réécrit le fichier sans son BOM |
| Caractère de contrôle invisible ajouté | un chemin Windows dont l'antislash n'est plus doublé (heredoc Bash, chaîne Python normale) : `\b` devient un retour arrière, `\a` une sonnerie, `\r` un retour chariot seul au milieu d'une ligne |
| Accents cassés ajoutés (é devenu &Atilde;&copy;, ’ devenu &acirc;&euro;&trade;) | texte UTF-8 lu comme du Windows-1252 puis réécrit en UTF-8 : `Get-Content` de PowerShell 5.1 sans `-Encoding` sur un fichier sans BOM, `open()` de Python sans `encoding=` sous Windows |
| Caractère de remplacement &#xFFFD; ajouté | octets décodés avec le mauvais encodage puis remplacés (`errors="replace"`), copier-coller d'un texte déjà abîmé |
| Dans un `.py`, séquence d'échappement invalide ajoutée, comme `"C:\dossier"` | chemin Windows dans une chaîne normale : avertissement `SyntaxWarning` à chaque lancement depuis Python 3.12, erreur annoncée pour une version future |
| Fichier texte réécrit en UTF-16 (avec ou sans BOM) : Git le prend ensuite pour un binaire, ses changements ne se lisent plus | la redirection `>` et `Out-File` sans `-Encoding` de PowerShell 5.1, qui écrivent en UTF-16 |

Un nouveau fichier n'a pas de version à laquelle se comparer : il n'est vérifié que pour les cinq derniers points, et
pour l'UTF-16 seulement s'il porte une extension de texte (`.txt`, `.md`, `.py`, `.json`, `.html`... liste `TEXTES`).

## Réparer

Pour l'UTF-16, les fins de ligne et le BOM, le message de refus donne la commande exacte :

```
python garde_fou.py --reparer src/style.css
git add src/style.css
```

Elle remet le fichier en UTF-8 s'il était passé en UTF-16, puis lui rend les fins de ligne et le BOM de la version
enregistrée, sans toucher au reste : vos ajouts restent. Pour un caractère invisible, des accents cassés ou un
antislash, le message donne les numéros de ligne : corrigez-les dans un éditeur, en comparant avec
`git show HEAD:src/style.css`.

Pour ne pas recommencer : en Python, lire et réécrire avec `encoding="utf-8", newline=""` (ou travailler en octets
avec `read_bytes` et `write_bytes`) ; en PowerShell 5.1, `[IO.File]::WriteAllText($chemin, $texte,
[Text.UTF8Encoding]::new($false))` plutôt que `Set-Content`.

## Contourner

Pour un changement voulu (passer un fichier en LF, retirer un BOM exprès) :

```
git commit --no-verify
```

Le hook est sauté pour ce commit seulement (avec les autres hooks `pre-commit` et `commit-msg`). Pour débrancher le
garde-fou : `git config --unset core.hooksPath` (option 1) ou supprimer `.git/hooks/pre-commit` (option 2).

## Limites

- Fichiers binaires sautés : une extension de la liste `BINAIRES` (images, sons, vidéos, polices, archives...) ou un
  octet nul dans les 8 000 premiers octets. Un fichier déjà en UTF-16 dans Git (un export du registre de Windows,
  par exemple) reste donc traité comme un binaire et n'est pas vérifié. L'UTF-32 n'est pas reconnu.
- Le texte est lu en UTF-8. Dans un fichier en Windows-1252 ou en Latin-1, ajouter une ligne accentuée déclenche une
  fausse alerte « caractère de remplacement » : `--no-verify`, ou passer le fichier en UTF-8.
- Seuls les accents cassés par la confusion UTF-8 / Windows-1252 sont reconnus. Un texte qui contient ces suites
  exprès (une page qui explique les encodages) déclenche une alerte.
- Les défauts sont comptés, pas localisés : si un commit en retire un et en ajoute un autre du même genre dans le
  même fichier, il passe.
- Les fins de ligne ne sont vérifiées que si la version enregistrée était tout en LF ou tout en CRLF.
- Les séquences d'échappement ne sont cherchées que dans les `.py`, et seulement si le script se compile avec le
  Python qui lance le garde-fou ; une erreur de syntaxe n'est pas signalée (ce n'est pas un vérificateur de code).
- Sans `--commit`, le garde-fou applique aux fichiers de travail la conversion des fins de ligne et les filtres de
  Git (`core.autocrlf`, `.gitattributes`), comme le ferait `git add`, et ignore les liens symboliques et les
  sous-modules. Avec `--commit`, il lit exactement ce qui est dans l'index.
- `--reparer` ne touche qu'aux fins de ligne et au BOM, d'après `HEAD`, dans le fichier de travail. Si Git convertit
  les fins de ligne dans votre dépôt, relancez le garde-fou après `git add`.
- Si le hook ne trouve pas Python 3.10 ou plus, ou pas `garde_fou.py`, il laisse passer le commit avec un
  avertissement, pour ne pas bloquer un poste mal équipé.

## Licence

MIT, voir [LICENSE](LICENSE).

Écrit par Pixotte (https://pixotte.fr) : sites internet, 3D, applications, accessibilité, SEO et GEO.

## In English

A Git `pre-commit` hook that refuses a commit when a text file has been damaged by accident: line endings changed,
BOM added or removed, invisible character, broken accents, invalid escape sequence in a Python script, text rewritten
as UTF-16. This damage barely shows in a `git diff`, and it breaks a script, a page or a configuration file.

After reading this page, you will know whether your current changes already damage a file, and you will be able to
block these accidents before they enter your history. Python 3.10 or later, standard library only; Windows, macOS and
Linux.

Try it now in your repository, without installing anything:

```
cd my-repo
python path/to/garde_fou.py
```

It lists what your uncommitted changes would damage, file by file, or answers
`garde-fou : 12 fichier(s) modifie(s), aucun abime.` ("12 modified files, none damaged"). It changes nothing.

Proof that each accident is caught: `python essai.py` creates a temporary Git repository, damages files one way at a
time and checks that the commit is refused (then deletes the repository). Its output is shown in the French section
above: 28 checks, from "fins de ligne LF passees en CRLF" (LF line endings turned into CRLF) to
"core.autocrlf=true : copie de travail en CRLF, aucune fausse alerte" (no false alarm on a CRLF working copy when
Git converts line endings).

The program's messages are in French, written without accents so that they stay readable in any terminal. In the
refusal example above: `fins de ligne changees` = line endings changed, `BOM ajoute` = BOM added,
`sequence d'echappement invalide` = invalid escape sequence, `fichier reecrit en UTF-16` = file rewritten as UTF-16,
`Remettre l'encodage, les fins de ligne et le BOM` = restore encoding, line endings and BOM,
`Enregistrer quand meme` = commit anyway.

### Install

**Option 1.** Copy `garde_fou.py` and the `hooks/` folder to the root of your repository, then:

```
git config core.hooksPath hooks
```

Commit `garde_fou.py` and `hooks/` to the repository: anyone who clones it only has to type this command once (Git
never enables a hook by itself after a clone). `core.hooksPath` replaces the `.git/hooks` folder: if you already have
other hooks there, move them to `hooks/` or use option 2.

**Option 2.** Copy `garde_fou.py` to the root of your repository and the hook to `.git/hooks/`:

```
cp hooks/pre-commit .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```

(`chmod` only on macOS and Linux; on Windows, copying is enough.)

The hook looks for `garde_fou.py` next to the `hooks/` folder, then at the root of the repository. It runs the Python
named by the `GARDE_FOU_PYTHON` environment variable if set, otherwise `python3`, `python`, then `py -3`. It is
written in `sh` and also works with Git for Windows, which ships that `sh`. On macOS and Linux, if Git says the hook
is ignored: `chmod +x hooks/pre-commit`.

### What it refuses

Each text file going into the commit is compared to its committed version (`HEAD`). Only what is added counts: a
defect already present in `HEAD` does not block.

| Accident | Usual cause |
|---|---|
| Line endings changed (LF turned into CRLF, or the reverse) or mixed | Python's `Path.write_text()` or `open(f, "w")` on Windows, which write CRLF; Git Bash's `sed -i`, which can strip the CRs; an editor set to the other line ending |
| BOM added or removed at the start of the file | PowerShell 5.1's `Set-Content -Encoding UTF8` and `Out-File -Encoding UTF8`, which always add a BOM; a tool that rewrites the file without its BOM |
| Invisible control character added | a Windows path whose backslash is no longer doubled (Bash heredoc, ordinary Python string): `\b` becomes a backspace, `\a` a bell, `\r` a lone carriage return in the middle of a line |
| Broken accents added (é turned into &Atilde;&copy;, ’ into &acirc;&euro;&trade;) | UTF-8 text read as Windows-1252 then written back as UTF-8: PowerShell 5.1's `Get-Content` without `-Encoding` on a file without BOM, Python's `open()` without `encoding=` on Windows |
| Replacement character &#xFFFD; added | bytes decoded with the wrong encoding then replaced (`errors="replace"`), copy-paste from already damaged text |
| In a `.py` file, invalid escape sequence added, such as `"C:\dossier"` | Windows path in an ordinary string: `SyntaxWarning` on every run since Python 3.12, announced as an error in a future version |
| Text file rewritten as UTF-16 (with or without BOM): Git then takes it for a binary, its changes can no longer be read | PowerShell 5.1's `>` redirection and `Out-File` without `-Encoding`, which write UTF-16 |

A new file has no version to compare with: only the last five points are checked, and UTF-16 only if the file has a
text extension (`.txt`, `.md`, `.py`, `.json`, `.html`... the `TEXTES` list).

### Repair

For UTF-16, line endings and BOM, the refusal message gives the exact command:

```
python garde_fou.py --reparer src/style.css
git add src/style.css
```

It turns the file back into UTF-8 if it had become UTF-16, then restores the line endings and BOM of the committed
version, without touching anything else: your additions stay. For an invisible character, broken accents or a
backslash, the message gives the line numbers: fix them in an editor, comparing with `git show HEAD:src/style.css`.

To avoid it next time: in Python, read and write with `encoding="utf-8", newline=""` (or work in bytes with
`read_bytes` and `write_bytes`); in PowerShell 5.1, `[IO.File]::WriteAllText($path, $text,
[Text.UTF8Encoding]::new($false))` rather than `Set-Content`.

### Bypass

For an intended change (converting a file to LF, removing a BOM on purpose):

```
git commit --no-verify
```

The hook is skipped for this commit only (along with any other `pre-commit` and `commit-msg` hooks). To unplug the
guard: `git config --unset core.hooksPath` (option 1) or delete `.git/hooks/pre-commit` (option 2).

### Limits

- Binary files are skipped: an extension from the `BINAIRES` list (images, sounds, videos, fonts, archives...) or a
  null byte in the first 8,000 bytes. A file already in UTF-16 in Git (a Windows registry export, for example) is
  therefore treated as a binary and not checked. UTF-32 is not recognised.
- Text is read as UTF-8. In a Windows-1252 or Latin-1 file, adding a line with accents triggers a false
  "replacement character" alarm: `--no-verify`, or convert the file to UTF-8.
- Only accents broken by the UTF-8 / Windows-1252 mix-up are recognised. Text that contains these sequences on
  purpose (a page explaining encodings) triggers an alarm.
- Defects are counted, not located: if a commit removes one and adds another of the same kind in the same file, it
  passes.
- Line endings are only checked if the committed version was all LF or all CRLF.
- Escape sequences are only looked for in `.py` files, and only if the script compiles with the Python running the
  guard; a syntax error is not reported (this is not a code checker).
- Without `--commit`, the guard applies Git's line-ending conversion and filters (`core.autocrlf`, `.gitattributes`)
  to the working files, as `git add` would, and ignores symbolic links and submodules. With `--commit`, it reads
  exactly what is in the index.
- `--reparer` only touches line endings and BOM, based on `HEAD`, in the working file. If Git converts line endings in
  your repository, run the guard again after `git add`.
- If the hook finds neither Python 3.10 or later nor `garde_fou.py`, it lets the commit through with a warning, so as
  not to block a machine that lacks them.

### Licence

MIT, see [LICENSE](LICENSE).

Written by Pixotte (https://pixotte.fr): websites, 3D, apps, accessibility, SEO and GEO.
