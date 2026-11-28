#!/bin/bash
# Exercise the real updater against a local, simulated next patch release.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd -P)
source_dir=${TKL_ZENCART_FIXTURE_SOURCE:?set to an extracted Zen Cart v2.2.2 tree}
archive=${TKL_ZENCART_FIXTURE_ARCHIVE:?set to its verified archive}
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
root=$fixture/root
web=$root/var/www/zencart
share=$root/usr/local/share/turnkey-zencart
mkdir -p "$(dirname "$web")" "$share" "$root/usr/local/lib/turnkey-zencart" "$root/var/cache" "$fixture/bin"
cp -a "$source_dir" "$web"
cp -a "$source_dir" "$fixture/candidate"
mv "$web/admin" "$web/manage"
cp "$web/includes/dist-configure.php" "$web/includes/configure.php"
cp "$web/manage/includes/dist-configure.php" "$web/manage/includes/configure.php"
cp "$repo/overlay/usr/local/lib/turnkey-zencart/"* "$root/usr/local/lib/turnkey-zencart/"
python3 "$root/usr/local/lib/turnkey-zencart/content-update-plan" record "$web" "$share/content-baseline.json"
python3 "$root/usr/local/lib/turnkey-zencart/customize-wizard" "$web/manage/index_setup_wizard.php"
# Databases created by the installer may use LF or CRLF for the sample address.
for sample in $'Store Name\nAddress\nCountry\nPhone' $'Store Name\r\nAddress\r\nCountry\r\nPhone'; do
    result=$(php -r 'define("STORE_NAME_ADDRESS", $argv[2]); preg_match('"'"'/^  \\$store_address = str_replace.*$/m'"'"', file_get_contents($argv[1]), $m); if (!$m) exit(2); eval($m[0]); echo $store_address === "" ? "blank" : "present";' \
        "$web/manage/index_setup_wizard.php" "$sample")
    [ "$result" = blank ]
done
result=$(php -r 'define("STORE_NAME_ADDRESS", "Real street address"); preg_match('"'"'/^  \\$store_address = str_replace.*$/m'"'"', file_get_contents($argv[1]), $m); if (!$m) exit(2); eval($m[0]); echo $store_address;' \
    "$web/manage/index_setup_wizard.php")
[ "$result" = 'Real street address' ]
printf '%s\n' '// upstream fixture change' >> "$fixture/candidate/admin/index_setup_wizard.php"
sed -i "s/PROJECT_VERSION_MINOR', '2.2'/PROJECT_VERSION_MINOR', '2.1'/" "$web/includes/version.php"
printf '%s\n' 'version=v2.2.1' 'tag_commit=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' \
    'archive_sha256=old' > "$share/source"
mkdir -p "$web/includes/languages/english/extra_definitions"
printf '%s\n' 'merchant title override' > "$web/includes/languages/english/extra_definitions/lang.turnkey.php"
printf '%s\n' 'merchant checkout content' > "$web/includes/languages/english/html_includes/define_checkout_success.php"
printf '%s\n' 'merchant checkout style' > "$web/includes/templates/classic/css/stylesheet_turnkey_checkout.css"
(cd "$web" && sha256sum manage/index_setup_wizard.php \
    includes/languages/english/lang.header.php includes/languages/english/lang.meta_tags.php \
    includes/templates/{template_default,classic,responsive_classic}/css/stylesheet.css > "$share/managed.sha256")
cat > "$fixture/bin/git" <<'SH'
#!/bin/bash
set -e
if [ "$1" = init ]; then mkdir -p "$3"; exit; fi
dir=$2
case "$3" in
    ls-remote) printf '%s\t%s\n' bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb refs/tags/v2.2.2 ;;
    fetch) cp -a "$FAKE_SOURCE/." "$dir/" ;;
    checkout) : ;;
    rev-parse) printf '%s\n' bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb ;;
    *) exit 2 ;;
esac
SH
cat > "$fixture/bin/curl" <<'SH'
#!/bin/bash
while [ "$1" != -o ]; do shift; done
cp "$FAKE_ARCHIVE" "$2"
SH
chmod +x "$fixture/bin/git" "$fixture/bin/curl"
export PATH="$fixture/bin:$PATH" FAKE_SOURCE="$fixture/candidate" FAKE_ARCHIVE="$archive"
export TKL_ZENCART_UPDATE_ROOT="$root"
updater=$repo/overlay/usr/local/sbin/turnkey-zencart-update
cp "$web/manage/index_setup_wizard.php" "$fixture/wizard"
printf '%s\n' '// merchant edit' >> "$web/manage/index_setup_wizard.php"
if "$updater" --apply > "$fixture/rejected.out" 2> "$fixture/rejected.err"; then
    echo 'modified managed wizard was accepted' >&2; exit 1
fi
grep -Fq 'managed Zen Cart files were modified' "$fixture/rejected.err"
grep -Fq 'merchant edit' "$web/manage/index_setup_wizard.php"
grep -Fxq 'version=v2.2.1' "$share/source"
cp "$fixture/wizard" "$web/manage/index_setup_wizard.php"
# An incompatible upstream wizard must also fail before installation.
cp "$fixture/candidate/admin/index_setup_wizard.php" "$fixture/candidate-wizard"
sed -i "s/\$store_address = STORE_NAME_ADDRESS;/\$store_address = '';/g" \
    "$fixture/candidate/admin/index_setup_wizard.php"
if "$updater" --apply > "$fixture/incompatible.out" 2> "$fixture/incompatible.err"; then
    echo 'updater accepted an incompatible upstream wizard' >&2; exit 1
fi
grep -Fq 'setup wizard no longer matches the expected source' "$fixture/incompatible.err"
cmp "$fixture/wizard" "$web/manage/index_setup_wizard.php"
grep -Fxq 'version=v2.2.1' "$share/source"
cp "$fixture/candidate-wizard" "$fixture/candidate/admin/index_setup_wizard.php"
# An upstream change to an edited content page must not overwrite the edit.
cp "$fixture/candidate/includes/languages/english/html_includes/define_checkout_success.php" "$fixture/checkout-upstream"
printf '%s\n' 'new upstream checkout content' > "$fixture/candidate/includes/languages/english/html_includes/define_checkout_success.php"
if "$updater" --apply > "$fixture/content-conflict.out" 2> "$fixture/content-conflict.err"; then
    echo 'updater accepted conflicting editable content' >&2; exit 1
fi
grep -Fq 'editable Zen Cart content conflicts with the update' "$fixture/content-conflict.err"
grep -Fxq 'merchant checkout content' "$web/includes/languages/english/html_includes/define_checkout_success.php"
grep -Fxq 'version=v2.2.1' "$share/source"
cp "$fixture/checkout-upstream" "$fixture/candidate/includes/languages/english/html_includes/define_checkout_success.php"
printf '%s\n' 'new upstream privacy content' > "$fixture/candidate/includes/languages/english/html_includes/define_privacy.php"
"$updater" --apply > "$fixture/applied.out"
grep -Fxq 'apply=complete' "$fixture/applied.out"
grep -Fq 'upstream fixture change' "$web/manage/index_setup_wizard.php"
grep -Fq 'Configure a payment method before accepting orders' "$web/manage/index_setup_wizard.php"
grep -Fxq 'merchant title override' "$web/includes/languages/english/extra_definitions/lang.turnkey.php"
grep -Fxq 'merchant checkout content' "$web/includes/languages/english/html_includes/define_checkout_success.php"
grep -Fxq 'new upstream privacy content' "$web/includes/languages/english/html_includes/define_privacy.php"
grep -Fxq 'merchant checkout style' "$web/includes/templates/classic/css/stylesheet_turnkey_checkout.css"
(cd "$web" && sha256sum --quiet -c "$share/managed.sha256")
grep -Fxq 'version=v2.2.2' "$share/source"
echo 'PASS: updater preserves merchant overrides, rejects modified managed files and applies updated upstream wizard'
