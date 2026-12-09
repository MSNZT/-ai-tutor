"""Explicit one-time download. The tutor never downloads this model itself."""
import os
import shutil
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from ai_tutor.inference.pronunciation import REPO,FILENAME,verify_model


def main():
    from huggingface_hub import hf_hub_download
    target=ROOT/'data'/'models'/FILENAME
    if target.is_file():
        verify_model(target)
        print('Already installed:',target);return
    source=hf_hub_download(repo_id=REPO,filename=FILENAME)
    verify_model(source)
    target.parent.mkdir(parents=True,exist_ok=True)
    tmp=target.with_suffix('.partial')
    try:
        shutil.copyfile(source,tmp);os.replace(tmp,target)
    finally:
        tmp.unlink(missing_ok=True)
    print('Installed:',target)

if __name__=='__main__':main()
