#!/bin/sh

set -eu

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
build_dir="$repo_dir/builddir"
install_prefix="$HOME/.local"

if [ -f "$build_dir/build.ninja" ]; then
    meson setup --reconfigure "$build_dir" --prefix="$install_prefix"
else
    meson setup "$build_dir" --prefix="$install_prefix"
fi

meson compile -C "$build_dir"

# A previous sudo or sandboxed install may leave Meson's generated log owned
# by another user. Preserve it under a backup name so Meson can create a new
# writable log; none of the actual build output is discarded.
install_log="$build_dir/meson-logs/install-log.txt"
if [ -e "$install_log" ] && [ ! -w "$install_log" ]; then
    mv "$install_log" "$install_log.previous.$$"
fi

meson install -C "$build_dir"

# Desktop sessions do not universally include ~/.local/bin in PATH. Use the
# absolute executable path so the launcher opens this fork's modern GTK4 UI
# instead of a distro or Flatpak version of Piper.
desktop_file="$install_prefix/share/applications/org.freedesktop.Piper.desktop"
if [ -f "$desktop_file" ]; then
    sed -i "s|^Exec=.*|Exec=$install_prefix/bin/piper-better-ui|" "$desktop_file"
fi

# Load the "Desktop" profile when the user logs in, undoing whatever game
# profile a crashed or killed game left on the mouse.
if [ "${PIPER_NO_AUTOSTART:-0}" != 1 ]; then
    autostart_dir="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
    mkdir -p "$autostart_dir"
    cat > "$autostart_dir/piper-desktop-profile.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Piper desktop profile
Comment=Load the mouse profile called Desktop at login
Exec=$install_prefix/bin/piper-profile --desktop --wait 120
Icon=org.freedesktop.Piper
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=5
EOF
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$install_prefix/share/applications"
fi

printf '\nPiper was installed for this user.\n'
printf 'Close any running Piper window, then open Piper from the application menu.\n'
printf 'Installed executable: %s/bin/piper-better-ui\n' "$install_prefix"
