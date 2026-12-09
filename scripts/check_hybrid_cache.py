"""Run on Apple Silicon: verify cache reuse against fresh greedy decoding."""
import argparse
from dataclasses import replace
from ai_tutor.config import Config
from ai_tutor.inference.llm import LLM, fit_messages


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='qwen35-9b')
    args = parser.parse_args()
    llm = LLM(replace(Config(), model=args.model, max_tokens=12))
    llm.sampler = llm.greedy
    system = 'You are an English tutor. Answer briefly in Russian.'
    history = []
    original_generate = llm.generate_tokens
    for user, reference in [
        ('I fine', 'Use am before fine.'),
        ('She don\'t like coffee', 'Use does not with she.'),
        ('What does gonna mean?', 'Informal going to before a verb.'),
    ]:
        cached_tokens = []
        def capture(*args, **kwargs):
            for chunk in original_generate(*args, **kwargs):
                cached_tokens.append(chunk.token)
                yield chunk
        llm.generate_tokens = capture
        answer = ''.join(llm.stream(system, history, user, reference))
        enriched = user + '\n\n[Reference material: use only if relevant]\n' + reference + '\n[/Reference material]'
        _, prompt = fit_messages(llm.render, system, history, enriched, llm.config.context_tokens)
        fresh_tokens = [c.token for c in original_generate(llm.model, llm.tokenizer,
                        prompt=prompt, max_tokens=llm.config.max_tokens,
                        sampler=llm.greedy, logits_processors=llm.processors)]
        llm.generate_tokens = original_generate
        print(f'prompt={len(prompt)} reused={llm.last_reused} greedy_match={cached_tokens == fresh_tokens}')
        if cached_tokens != fresh_tokens:
            raise SystemExit('Greedy tokens differ: inspect numerical differences before enabling cache.')
        if history and not llm.last_reused:
            raise SystemExit('No reuse on subsequent turn.')
        history.extend([{'role':'user','content':user},{'role':'assistant','content':answer}])
    print('Hybrid cache smoke test passed.')

if __name__ == '__main__':
    main()
