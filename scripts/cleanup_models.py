"""Preview exact retired Hugging Face model repositories; --apply removes them."""
import argparse
from huggingface_hub import scan_cache_dir

RETIRED = {
    'mlx-community/Qwen3.5-9B-4bit',
    'mlx-community/gemma-4-12B-it-4bit',
    'mlx-community/gemma-4-12B-it-qat-4bit',
    'mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit',
    'mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-4bit',
    'mlx-community/VoxCPM2-8bit',
}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    try:
        info=scan_cache_dir()
    except FileNotFoundError as exc:
        print(f"Cache not found: {exc}")
        return
    protected = {rev.commit_hash for repo in info.repos
                 if repo.repo_type != 'model' or repo.repo_id not in RETIRED
                 for rev in repo.revisions}
    revisions=[]
    for repo in sorted(info.repos,key=lambda r:r.repo_id):
        if repo.repo_type=='model' and repo.repo_id in RETIRED:
            print(f'{repo.repo_id}: {repo.size_on_disk/1e9:.2f} GB')
            revisions.extend(r.commit_hash for r in repo.revisions if r.commit_hash not in protected)
            if any(r.commit_hash in protected for r in repo.revisions):
                print('  Shared revision left untouched.')
    if not revisions:
        print('No retired models found');return
    strategy=info.delete_revisions(*revisions)
    print('Potential reclaim:',strategy.expected_freed_size_str)
    if args.apply:
        strategy.execute()
        print('Retired cached revisions removed.')
    else:print('Preview only. Use --apply to execute.')


if __name__=='__main__':main()
