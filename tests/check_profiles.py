import importlib.util
import json
from pathlib import Path
from unittest.mock import patch
import tempfile
import subprocess

spec = importlib.util.spec_from_file_location('profiles', Path(__file__).resolve().parents[1] / 'src/claude-profiles.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
temporary = tempfile.TemporaryDirectory(prefix='profiles-check-')
home = Path(temporary.name)
app = home / 'Claude.app'
app.mkdir()
source = home / '.claude'
source.mkdir()
(source / 'settings.json').write_text(json.dumps({'env': {'ANTHROPIC_API_KEY': 'private', 'ANTHROPIC_CUSTOM_HEADERS': 'Authorization: Bearer synthetic-test-value', 'SAFE_SETTING': 'yes'}, 'apiKeyHelper': 'secret', 'enabledPlugins': {'personal': True}}))
(source / 'settings.local.json').write_text(json.dumps({'env': {'CLAUDE_CODE_OAUTH_TOKEN': 'private', 'LOCAL_SETTING': 'yes'}, 'apiKeyHelper': 'secret', 'hooks': {'SessionStart': []}}))
(source / 'CLAUDE.md').write_text('instructions')
(source / 'output-styles').mkdir()
(source / 'output-styles/concise.md').write_text('style')
(home / '.claude.json').write_text(json.dumps({'oauthAccount': {'email': 'personal'}, 'mcpServers': {'example': {'command': 'example'}}}))
original = {f: f.read_bytes() for f in home.rglob('*') if f.is_file()}
with patch.object(Path, 'home', return_value=home), patch.object(p, 'ROOT', home / 'Library/Application Support/Claude-Profile-Launcher'), patch.object(p, 'APP', app):
    for index, path in enumerate((source / 'settings.json', source / 'settings.local.json', home / '.claude.json')):
        before = path.read_bytes()
        try:
            path.write_text('{broken')
            try:
                p.install('broken-' + str(index))
            except json.JSONDecodeError:
                pass
            else:
                raise AssertionError('Malformed source should prevent profile creation')
            assert all(not target.exists() for target in p.paths('broken-' + str(index)))
            assert not (home / f'Applications/Claude Profiles/Claude BROKEN-{index}.app').exists()
        finally:
            path.write_bytes(before)
    p.install('cla')
    p.install('third')
    launcher = home / 'Applications/Claude Profiles/Claude CLA.app/Contents/MacOS/launch'
    assert str(p.ROOT / 'python') in launcher.read_text()
    assert p.sys.executable not in launcher.read_text()
    code, data = p.paths('cla')
    settings = json.loads((code / 'settings.json').read_text())
    assert settings['env'] == {'SAFE_SETTING': 'yes'}
    assert 'apiKeyHelper' not in settings and 'enabledPlugins' not in settings
    local = json.loads((code / 'settings.local.json').read_text())
    assert local['env'] == {'LOCAL_SETTING': 'yes'}
    assert 'apiKeyHelper' not in local
    assert local['hooks'] == {'SessionStart': []}
    assert (code / 'output-styles/concise.md').read_text() == 'style'
    imports_personal = '@~/.claude/CLAUDE.md\n'
    assert (code / 'CLAUDE.md').read_text() == imports_personal
    (code / 'CLAUDE.md').write_text('outdated instructions')
    p.sync(code)
    assert (code / 'CLAUDE.md').read_text() == imports_personal, 'A copy left by an earlier sync should become the import'
    assert 'oauthAccount' not in json.loads((code / '.claude.json').read_text())
    settings['enabledPlugins'] = {'cla-only': True}
    (code / 'settings.json').write_text(json.dumps(settings))
    mixed = json.loads((code / '.claude.json').read_text())
    mixed['oauthAccount'] = {'email': 'cla'}
    (code / '.claude.json').write_text(json.dumps(mixed))
    p.sync(code)
    assert json.loads((code / 'settings.json').read_text())['enabledPlugins'] == {'cla-only': True}
    assert json.loads((code / '.claude.json').read_text())['oauthAccount'] == {'email': 'cla'}
    agents_md = lambda: json.loads((code / 'settings.json').read_text())['pluginConfigs']['cc-plugin-agents-md@builtin']['options']['instructionFiles']
    assert agents_md() == 'claude-md-and-agents-md', 'AGENTS.md must load despite ~/.claude/CLAUDE.md'
    settings = json.loads((code / 'settings.json').read_text())
    settings['pluginConfigs']['cc-plugin-agents-md@builtin']['options']['instructionFiles'] = 'claude-md'
    (code / 'settings.json').write_text(json.dumps(settings))
    p.sync(code)
    assert agents_md() == 'claude-md', 'A profile choice must survive the sync'
    # The profile's own permission rules and skill overrides stay on top of the shared ones.
    shared_before = (source / 'settings.json').read_bytes()
    shared_settings = json.loads(shared_before)
    shared_settings['permissions'] = {'deny': ['Bash(sudo *)'], 'ask': ['Read(**/.env)', 'Bash(old *)'], 'defaultMode': 'auto'}
    shared_settings['skillOverrides'] = {'unused-skill': 'name-only', 'work-skill': 'name-only'}
    (source / 'settings.json').write_text(json.dumps(shared_settings))
    p.sync(code)
    settings = json.loads((code / 'settings.json').read_text())
    settings['permissions']['deny'].append('Read(**/.env)')
    settings['skillOverrides'].update({'work-skill': 'on', 'personal-skill': 'name-only'})
    (code / 'settings.json').write_text(json.dumps(settings))
    shared_settings['permissions']['ask'].remove('Bash(old *)')
    shared_settings['permissions']['deny'].append('Bash(dd *)')
    del shared_settings['skillOverrides']['unused-skill']
    (source / 'settings.json').write_text(json.dumps(shared_settings))
    p.sync(code)
    expected_permissions = {'deny': ['Bash(sudo *)', 'Bash(dd *)', 'Read(**/.env)'], 'ask': ['Read(**/.env)'], 'defaultMode': 'auto'}
    expected_overrides = {'work-skill': 'on', 'personal-skill': 'name-only'}
    settings = json.loads((code / 'settings.json').read_text())
    assert settings['permissions'] == expected_permissions, 'Own rules stay, a rule removed from ~/.claude leaves'
    assert settings['skillOverrides'] == expected_overrides, 'Own overrides stay and win over the shared ones'
    # Profiles synced before the record held settings: rules absent from the shared file are the profile's own.
    record = json.loads((code / 'profile-sync.json').read_text())
    del record['settings']
    (code / 'profile-sync.json').write_text(json.dumps(record))
    p.sync(code)
    settings = json.loads((code / 'settings.json').read_text())
    assert settings['permissions'] == expected_permissions and settings['skillOverrides'] == expected_overrides
    (source / 'settings.json').write_bytes(shared_before)
    # A shared rule revoked while ~/.claude/settings.local.json was missing still leaves the profile.
    local_before = (source / 'settings.local.json').read_bytes()
    (source / 'settings.local.json').write_text(json.dumps({'permissions': {'allow': ['Bash(curl *)']}}))
    p.sync(code)
    (source / 'settings.local.json').unlink()
    p.sync(code)
    (source / 'settings.local.json').write_text(json.dumps({'permissions': {'allow': ['Read']}}))
    p.sync(code)
    assert json.loads((code / 'settings.local.json').read_text())['permissions']['allow'] == ['Read']
    (source / 'settings.local.json').write_bytes(local_before)
    p.sync(code)
    # A skill installer can link a profile skill to the same shared folder as the personal one.
    shared = home / '.agents/skills/example-skill'
    shared.mkdir(parents=True)
    (shared / 'SKILL.md').write_text('skill')
    (source / 'skills').mkdir()
    (source / 'skills/example-skill').symlink_to(shared)
    (code / 'skills').mkdir()
    (code / 'skills/example-skill').symlink_to(shared)
    p.sync(code)
    assert not (code / 'skills/example-skill').is_symlink() and (code / 'skills/example-skill/SKILL.md').read_text() == 'skill'
    assert shared.is_dir() and (shared / 'SKILL.md').read_text() == 'skill'
    # claude.ai skills of the personal account stay out; the profile's own account folder stays in.
    (source / 'skills/synced/personal-account/letter').mkdir(parents=True)
    (source / 'skills/synced/personal-account/letter/SKILL.md').write_text('personal claude.ai skill')
    (code / 'skills/synced/cla-account').mkdir(parents=True)
    (code / 'skills/synced/cla-account/manifest.json').write_text('{}')
    # A skill installed in this profile alone, and one with a nested folder that the default profile drops later.
    (code / 'skills/cla-only').mkdir(parents=True)
    (code / 'skills/cla-only/SKILL.md').write_text('cla skill')
    (source / 'skills/old-skill/references').mkdir(parents=True)
    (source / 'skills/old-skill/SKILL.md').write_text('old')
    (source / 'skills/old-skill/references/notes.md').write_text('notes')
    (source / 'agents').mkdir()
    (source / 'agents/reviewer.md').write_text('agent')
    p.sync(code)
    assert not (code / 'skills/synced/personal-account').exists(), 'Another account’s claude.ai skills must not be copied'
    assert (code / 'skills/synced/cla-account/manifest.json').exists()
    assert (code / 'skills/old-skill/references/notes.md').read_text() == 'notes' and (code / 'agents/reviewer.md').exists()
    copied = json.loads((code / 'profile-sync.json').read_text())['copied']
    assert 'skills/old-skill/references/notes.md' in copied and 'skills/example-skill/SKILL.md' in copied
    assert not any(rel.startswith('skills/synced/') or rel.startswith('skills/cla-only/') for rel in copied)
    (source / 'skills/old-skill/references/notes.md').unlink()
    (source / 'skills/old-skill/references').rmdir()
    (source / 'skills/old-skill/SKILL.md').unlink()
    (source / 'skills/old-skill').rmdir()
    (source / 'agents/reviewer.md').unlink()
    p.sync(code)
    assert not (code / 'skills/old-skill').exists(), 'A skill deleted in the default profile must leave the profile, empty folders included'
    assert not (code / 'agents/reviewer.md').exists() and (code / 'agents').is_dir()
    removed = list((p.ROOT / 'removed-by-sync' / 'claude-cla').glob('*/skills/old-skill/references/notes.md'))
    assert len(removed) == 1 and removed[0].read_text() == 'notes', 'A removed file must be kept aside'
    assert (code / 'skills/cla-only/SKILL.md').read_text() == 'cla skill', 'A skill installed in this profile alone must stay'
    assert (code / 'skills/example-skill/SKILL.md').read_text() == 'skill'
    assert (code / 'skills/synced/cla-account/manifest.json').exists()
    # Without a record (profiles synced before it existed), leftovers inside a skill of ~/.claude go, the profile's own skills stay.
    (code / 'profile-sync.json').unlink()
    (code / 'skills/example-skill/old-reference.md').write_text('left by an earlier sync')
    p.sync(code)
    assert not (code / 'skills/example-skill/old-reference.md').exists() and (code / 'skills/example-skill/SKILL.md').exists()
    assert (code / 'skills/cla-only/SKILL.md').read_text() == 'cla skill' and (code / 'skills/synced/cla-account/manifest.json').exists()
    # Each profile keeps its own deleted skills; the default profile's are never copied or moved.
    (source / 'skills/.trash/123-personal').mkdir(parents=True)
    (source / 'skills/.trash/123-personal/SKILL.md').write_text('deleted personal skill')
    (code / 'skills/.trash/456-cla').mkdir(parents=True)
    (code / 'skills/.trash/456-cla/SKILL.md').write_text('deleted cla skill')
    (code / 'skills/example-skill/node_modules/dep').mkdir(parents=True)
    (code / 'skills/example-skill/node_modules/dep/index.js').write_text('installed in the profile')
    (code / 'profile-sync.json').unlink()
    p.sync(code)
    assert not (code / 'skills/.trash/123-personal').exists() and (code / 'skills/.trash/456-cla/SKILL.md').exists()
    assert (code / 'skills/example-skill/node_modules/dep/index.js').exists(), 'Files the copy never writes belong to the profile'
    # A file renamed only by case stays: macOS sees the old and new names as the same file.
    (source / 'skills/example-skill/SKILL.md').rename(source / 'skills/example-skill/skill.md')
    p.sync(code)
    (source / 'skills/example-skill/skill.md').rename(source / 'skills/example-skill/SKILL.md')
    p.sync(code)
    assert (code / 'skills/example-skill/SKILL.md').read_text() == 'skill'
    # A tampered record never reaches outside the shared folders.
    (home / 'outside.txt').write_text('keep')
    (code / 'profile-sync.json').write_text(json.dumps({'version': 1, 'copied': ['../outside.txt', 'settings.json', 'skills/../../outside.txt']}))
    p.sync(code)
    assert (home / 'outside.txt').read_text() == 'keep' and (code / 'settings.json').exists()
    # A profile skill linked to a shared folder is never emptied, even when its name was copied before.
    linked = home / '.agents/skills/linked-skill'
    linked.mkdir(parents=True)
    (linked / 'SKILL.md').write_text('shared by another tool')
    (code / 'skills/linked-skill').symlink_to(linked)
    (code / 'profile-sync.json').write_text(json.dumps({'version': 1, 'copied': ['skills/linked-skill/SKILL.md']}))
    p.sync(code)
    assert (linked / 'SKILL.md').read_text() == 'shared by another tool' and (code / 'skills/linked-skill').is_symlink()
    with patch.object(p.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, f'111 {p.APP}/Contents/MacOS/Claude\n123 {p.APP}/Contents/MacOS/Claude --user-data-dir={data}-other\n456 {p.APP}/Contents/MacOS/Claude --user-data-dir={data}\n')):
        assert p.processes(data) == [456]
        assert p.processes(None) == [111]
        profiles = p.profiles()
        assert [profile['id'] for profile in profiles] == ['__personal__', 'cla', 'third']
        assert [profile['pid'] for profile in profiles] == [111, 456, None]
        assert [profile['managed'] for profile in profiles] == [False, True, True]
        assert profiles[0]['code'] == str(source)
        assert profiles[1]['code'] == str(code) and profiles[1]['data'] == str(data)
        assert profiles[1]['shared'] is True
    with patch.object(p, 'processes', side_effect=[[], [456]]), patch.object(p.subprocess, 'run') as run:
        p.launch('cla')
        argv = run.call_args.args[0]
        assert 'CLAUDE_CONFIG_DIR=' + str(code) in argv
        assert 'CLAUDE_USER_DATA_DIR=' + str(data) in argv
    p.configure('cla', False)
    settings = json.loads((code / 'settings.json').read_text())
    settings['env']['SAFE_SETTING'] = 'profile-specific'
    (code / 'settings.json').write_text(json.dumps(settings))
    independent = (code / 'settings.json').read_bytes()
    with patch.object(p, 'processes', side_effect=[[], [456]]), patch.object(p.subprocess, 'run'):
        p.launch('cla')
    assert (code / 'settings.json').read_bytes() == independent
    with patch.object(p, 'processes', return_value=[]):
        assert p.profiles()[1]['shared'] is False
    p.configure('cla', True)
    assert (code / 'settings.json').read_bytes() == independent
    with patch.object(p, 'processes', side_effect=[[], [456]]), patch.object(p.subprocess, 'run'):
        p.launch('cla')
    settings = json.loads((code / 'settings.json').read_text())
    assert settings['env']['SAFE_SETTING'] == 'yes'
    assert settings['enabledPlugins'] == {'cla-only': True}
    assert json.loads((code / '.claude.json').read_text())['oauthAccount'] == {'email': 'cla'}
    with patch.object(p.sys, 'argv', ['profiles', 'sync', 'cla']), patch.object(p, 'processes', return_value=[456]), patch.object(p, 'sync') as synchronize:
        assert p.main() == 1
        synchronize.assert_not_called()
    assert all(f.read_bytes() == before for f, before in original.items())
print('PASS: malformed-source preflight, profile inventory, auth/plugin isolation, independent/shared launch behavior, active sync refusal, exact process match, launch environment, original unchanged')
