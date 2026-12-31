"""Read a protected GitHub Actions run and the current preview ref. No publication."""
import io
import json
import re
import shutil
import subprocess
import zipfile

from autogate import require


def github(endpoint):
    exe = shutil.which('gh')
    require(exe, 'GitHub CLI required for live confirmation')
    response = subprocess.run([exe, 'api', '--hostname', 'github.com', '--method', 'GET', endpoint],
                              capture_output=True, timeout=45)
    require(response.returncode == 0, 'GitHub observation unavailable. Keep the release pending.')
    return response.stdout


def latest(repo, sha, read=github):
    """Never fall back to a previous green run after a failed or incomplete redeploy."""
    require(re.fullmatch(r'[\w-]+/[\w.-]+', repo, re.ASCII) and repo.split('/')[1] not in ('.','..')
            and re.fullmatch('[0-9a-f]{40}', sha), 'invalid observation target')
    url = f'repos/{repo}/actions/workflows/tlc-hml.yml/runs?branch=develop-mix&head_sha={sha}'
    runs = [r for r in json.loads(read(url))['workflow_runs'] if r['head_sha'] == sha]
    if runs:
        run = max(runs, key=lambda r:r['run_number'])
        if run['status'] == 'completed' and run['conclusion'] == 'success':
            return str(run['id'])
    return None


def confirm(repo, sha, run_id, read=github):
    """Trust the protected workflow and repository policy, never a user-supplied receipt file."""
    require(re.fullmatch(r'[\w-]+/[\w.-]+', repo, re.ASCII) and repo.split('/')[1] not in ('.', '..')
            and re.fullmatch('[0-9a-f]{40}', sha) and re.fullmatch('[1-9][0-9]*', run_id),
            'expected repository, full revision and numeric run ID')
    base = 'repos/' + repo
    url = base + '/actions/runs/' + run_id
    run = json.loads(read(url))
    require(str(run['id']) == run_id and run['status'] == 'completed' and run['conclusion'] == 'success'
            and run['event'] in ('push', 'workflow_dispatch')
            and run['path'] == '.github/workflows/tlc-hml.yml'
            and run['head_branch'] == 'develop-mix' and run['head_sha'] == sha
            and run['head_repository']['full_name'].casefold() == repo.casefold(),
            'expected a successful trusted run for this exact candidate')
    items = [item for item in json.loads(read(url+'/artifacts'))['artifacts']
             if item['name'] == 'tlc-hml-'+sha and item['expired'] is False]
    require(len(items) == 1 and type(items[0]['id']) is int and items[0].get('size_in_bytes', 0) <= 65536,
            'missing, expired, oversized or ambiguous receipt')
    blob = read(base + '/actions/artifacts/' + str(items[0]['id']) + '/zip')
    require(len(blob) <= 65536, 'oversized artifact')
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        require(archive.namelist() == ['receipt.json'] and archive.infolist()[0].file_size <= 16384,
                'expected a single small receipt')
        result = json.loads(archive.read('receipt.json'))
    require(set(result) == {'schema','sha','status','run_id','run_attempt','environment',
                            'health','smoke','api_image','app_image'}
            and result['api_image'] != result['app_image']
            and type(result['schema']) is int and result['schema'] == 1 and result['sha'] == sha
            and result['run_id'] == run_id and result['run_attempt'] == str(run['run_attempt'])
            and result['environment'] == 'homologacao' and result['status'] == 'success'
            and result['health'] is True and result['smoke'] is True
            and all(re.fullmatch('sha256:[0-9a-f]{64}', result[k]) for k in ('api_image', 'app_image')),
            'receipt does not prove this deployment')
    for branch in ('develop-preview', 'develop-mix'):
        require(json.loads(read(base+'/git/ref/heads/'+branch))['object']['sha'] == sha,
                branch+' no longer matches this release')
    require(latest(repo, sha, read) == run_id, 'superseded or incomplete deployment')
    return result
