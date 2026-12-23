# README CLI demo. From the repo root, with the dev venv active:
#   vhs docs/assets/cli.tape

Output docs/assets/cli.gif

Require python

Set Shell "bash"
# Width 865 at Menlo 16 gives 80 columns; Height 650 gives 30 rows.
Set FontFamily "Menlo"
Set FontSize 16
Set Width 865
Set Height 650
Set Padding 20
Set WindowBar Colorful
Set Framerate 15
Set TypingSpeed 40ms
# the colors of rich's SVG export, to match the still screenshots.
Set Theme { "name": "rich-svg", "background": "#292929", "foreground": "#c5c8c6", "cursor": "#c5c8c6", "selection": "#4b4e55", "black": "#4b4e55", "red": "#cc555a", "green": "#98a84b", "yellow": "#d0b344", "blue": "#608ab1", "magenta": "#98729f", "cyan": "#68a0b3", "white": "#c5c8c6", "brightBlack": "#9a9b99", "brightRed": "#ff2627", "brightGreen": "#00823d", "brightYellow": "#d08442", "brightBlue": "#1984e9", "brightMagenta": "#ff2c7a", "brightCyan": "#398280", "brightWhite": "#fdfdc5" }

Hide
Type `export TASKLI_PATH="$(mktemp -d)" COLORTERM=truecolor`
Enter
Type "unset FORCE_COLOR NO_COLOR"
Enter
Type `REPO="$PWD"; tk() { python "$REPO/scripts/demo_tk.py" "$@"; }`
Enter
Type "tk --seed"
Enter
Sleep 4s
Type "PS1='$ '; clear"
Enter
Sleep 1s
Show


Sleep 500ms
Type `tk`
Enter
Sleep 2500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk --lists`
Enter
Sleep 2500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk -a "Book flights"`
Enter
Sleep 1200ms
Type `tk work -a "Prepare slides" -p high --tag launch --due friday`
Enter
Sleep 1500ms
Type `tk -a "Draft outline" --under 17`
Enter
Sleep 1500ms
Type `tk -i 17.1`
Enter
Sleep 1200ms
Type `tk -d 7`
Enter
Sleep 1500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk work --all`
Enter
Sleep 3500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk -e 8 -p high --due "next week"`
Enter
Sleep 1500ms
Type `tk work --all -p high`
Enter
Sleep 3s

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk -D 6`
Enter
Sleep 3500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk -rm 5`
Enter
Sleep 1200ms
Type `tk --trash`
Enter
Sleep 2s
Type `tk --undo`
Enter
Sleep 2s

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk --agenda`
Enter
Sleep 3500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk --find release`
Enter
Sleep 2500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk work -p high --save-view focus`
Enter
Sleep 1500ms
Type `tk @focus`
Enter
Sleep 3s

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk --log 3`
Enter
Sleep 3500ms

Hide
Type "clear"
Enter
Sleep 500ms
Show
Type `tk --stats`
Enter
Sleep 4s
