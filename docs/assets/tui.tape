# README TUI demo. From the repo root, with the dev venv active:
#   vhs docs/assets/tui.tape

Output docs/assets/tui.gif

Require python

Set Shell "bash"
# Width 905 at Menlo 16 gives 84 columns; Height 650 gives 30 rows.
Set FontFamily "Menlo"
Set FontSize 16
Set Width 905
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
Type "tk work -p high --save-view focus"
Enter
Sleep 1s
Type "PS1='$ '; clear"
Enter
Sleep 1s
Show


Sleep 300ms
Type "tk --ui"
Enter
Wait+Screen /Add task/
Sleep 2s

# from the inbox to the lists, then into work.
Left
Sleep 800ms
Down
Sleep 800ms
Enter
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
Sleep 1500ms
Escape
Sleep 500ms

# add a task with a priority and a due date.
Type@250ms "jj"
Type "a"
Wait+Screen /esc cancel/
Sleep 400ms
Type "Update the docs site"
Tab
Sleep 300ms
Enter
Sleep 300ms
Down@250ms 3
Sleep 300ms
Enter
Sleep 300ms
Tab
Type "friday"
Sleep 800ms
Enter
Sleep 1500ms

# remove it, to restore from the trash later.
Type "r"
Sleep 1500ms

# filter form, then clear.
Type "f"
Sleep 800ms
# up from the Tag field to the Priority dropdown.
Shift+Tab
Sleep 300ms
Enter
Sleep 300ms
Down@250ms 3
Sleep 300ms
Enter
Sleep 600ms
Ctrl+S
Sleep 2500ms
Escape
Sleep 800ms

# quick filter.
Type "/"
Sleep 500ms
Type@150ms "release"
Sleep 1500ms
Escape
Sleep 800ms

# search every list.
Ctrl+F
Sleep 800ms
Type@150ms "the"
Sleep 2s
Down
Sleep 800ms
Down
Sleep 800ms
Escape
Sleep 1s

# Agenda, Done, then restore from the Trash.
Shift+Tab
Sleep 2500ms
Shift+Tab
Sleep 2500ms
Shift+Tab
Sleep 1500ms
Type "r"
Sleep 2s
Shift+Tab
Sleep 1s

# command palette, to jump to a list.
Ctrl+P
Sleep 1s
Type@150ms "meet"
Sleep 1500ms
Enter
Sleep 2s

# jump mode, to the Agenda tab and back.
Ctrl+O
Sleep 1500ms
Type "s"
Sleep 1500ms
Ctrl+O
Sleep 800ms
Type "a"
Sleep 1s

# theme picker, then undo.
Type "t"
Sleep 800ms
Type@150ms "nord"
Sleep 800ms
Enter
Sleep 2s
Ctrl+Z
Sleep 1500ms

# open the saved view, then zoom in on a task's details.
Left
Sleep 800ms
# two rows down, past the "views" heading.
Down@400ms 2
Sleep 600ms
Enter
Sleep 2500ms
Right
Sleep 800ms
Type "z"
Sleep 2500ms
Type "z"
Sleep 4s

# every key.
Type "h"
Sleep 3s
Escape
Sleep 800ms
Type "q"
Sleep 500ms
