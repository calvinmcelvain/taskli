# README TUI demo. From the repo root, with the dev venv active:
#   vhs docs/assets/tui.tape

Output docs/assets/tui.gif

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

Sleep 300ms
Type "tk --ui work"
Enter
Wait+Screen /Add task/
Sleep 1500ms

# mark "Cut release branch" and "Tag the build", then finish both.
Type@300ms "jj"
Space
Sleep 400ms
Down
Sleep 300ms
Space
Sleep 800ms
Type "d"
Sleep 1800ms
Escape
Sleep 500ms

# down to the top-level "Submit timesheet", so the new task is top level.
Type@250ms "jj"
Type "a"
Wait+Screen /esc cancel/
Sleep 400ms
Type "Update the docs site"
Sleep 500ms
Enter
Sleep 1500ms

# close and reopen the sublist under its header.
Type@250ms "jj"
Sleep 300ms
Enter
Sleep 1s
Enter
Sleep 1s

# Agenda, then Done.
Shift+Tab
Sleep 2s
Shift+Tab
Sleep 2500ms
Type "q"
Sleep 500ms
