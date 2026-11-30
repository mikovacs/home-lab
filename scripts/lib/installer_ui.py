"""Dependency-free terminal presentation; plain output remains usable over SSH."""
import os
import shutil
import sys
import textwrap

TOOLS = [
    ('u', 'Named users and explicit application access groups', 'identity provisioned'),
    ('e', 'iCloud custom-domain outgoing mail for Authentik', 'private secrets prepared'),
    ('w', 'Ordered onboarding with saved progress and manual procedures', 'selected applications started'),
    ('f', 'FileBrowser bootstrap cleanup and user source scopes', 'storage running; native admin'),
    ('j', 'Jellyfin owner, libraries, viewer policy and LAN/proxy', 'media running'),
    ('m', 'Media paths, native connections and indexer sync', 'media running'),
    ('l', 'Register reviewed single titles or import manifests', 'media paths configured'),
    ('c', 'Bazarr / Jellyfin settings and verified acceleration', 'selected application running'),
    ('o', 'Restricted native OIDC providers', 'identity ready'),
    ('i', 'AI budget, owner bootstrap, persistent OIDC and model test', 'AI explicitly selected'),
    ('k', 'Kuma owner, monitors and selected iCloud/Resend notifications', 'monitoring running'),
    ('b', 'Version-matched Beszel host agent', 'monitoring prepared'),
    ('t', 'Tailscale server-only route and administrator sources', 'server enrolled'),
    ('r', 'Review Radarr OIDC single-proxy trust', 'Traefik and Radarr running'),
    ('v', 'Verify staged restore databases', 'new staged restore directory'),
    ('a', 'Application evidence / adopt existing setup', 'inspect before acceptance'),
    ('g', 'Resumable manual setup guide', 'available at any stage'),
    ('p', 'Read-only hardware discovery', 'no host changes'),
    ('d', 'Disable the local Cloudflare Tunnel routes', 'does not withdraw direct Jellyfin'),
]


def tools():
    width = max(32, min(88, shutil.get_terminal_size((80, 24)).columns))
    print('\n' + textwrap.fill('Application tools — enter a key, or back', width=width))
    for key, label, prerequisite in TOOLS:
        print(textwrap.fill(f' {key}  {label} [{prerequisite}]', width=width, subsequent_indent='    '))


def menu(actions, completed):
    color = sys.stdout.isatty() and os.environ.get('TERM') != 'dumb' and 'NO_COLOR' not in os.environ
    cyan, green, reset = ('\033[36m', '\033[32m', '\033[0m') if color else ('', '', '')
    width = max(32, min(88, shutil.get_terminal_size((80, 24)).columns))
    def line(value):
        print(textwrap.fill(value, width=width, subsequent_indent='     '))
    count = sum(key in completed for key, _, _ in actions)
    print('\n' + cyan + '=' * width)
    line('  HOMELAB  /  Installation workspace' + reset)
    line(f'  {count}/{len(actions)} stages recorded | Resume safely at any time')
    print(cyan + '-' * width + reset)
    line('  n  First installation / resume (configurable storage)')
    for number, (key, label, _) in enumerate(actions, 1):
        status = green + 'DONE' + reset if key in completed else 'NEXT'
        wrapped = textwrap.wrap(label, width=width - 11) or ['']
        print(f' {number:2}  {status}  {wrapped[0]}')
        for continuation in wrapped[1:]: print(' ' * 11 + continuation)
    print(cyan + '-' * width + reset)
    line('  w  Guided onboarding and detailed manual procedures')
    line('  ?  Application tools and prerequisites (f j m l c o i k b t r v)')
    line('  a  Evidence/adopt   g  Guide   p  Discover   d  Disable tunnel')
    line('  0  Save progress and exit')
