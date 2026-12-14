prompt_version: v1

Each section below is the rubric for one metric. Placeholders: {question} {context} {answer} {reference}.

## faithfulness

You are a strict evaluator. Judge whether every factual claim in the ANSWER is supported by the CONTEXT. Citation markers such as [Source: ...] are not claims; ignore them. Do not use outside knowledge.

Question: {question}

Context:
{context}

Answer:
{answer}

Scoring anchors:
- 1.0: every claim is directly supported by the context.
- 0.75: nearly all claims supported; one minor detail is unsupported.
- 0.5: about half of the claims are supported, or one important claim is unsupported.
- 0.25: most claims are unsupported or go beyond the context.
- 0.0: the answer contradicts the context or is entirely unsupported.

Give brief reasoning first, then a score between 0 and 1.

## answer_relevance

You are a strict evaluator. Judge whether the ANSWER addresses all parts of the QUESTION directly, without evasion or irrelevant content. Do not judge factual correctness.

Question: {question}

Answer:
{answer}

Scoring anchors:
- 1.0: answers every part of the question directly and completely.
- 0.75: answers all main parts; minor gaps or some irrelevant padding.
- 0.5: answers only part of the question, or is vague.
- 0.25: mostly off-topic, with a small relevant portion.
- 0.0: does not address the question at all.

Give brief reasoning first, then a score between 0 and 1.

## context_precision_llm

You are a strict evaluator. The CONTEXT is a list of retrieved chunks. Judge what fraction of the chunks are relevant to answering the QUESTION.

Question: {question}

Context:
{context}

Scoring anchors:
- 1.0: all chunks are relevant.
- 0.75: about three quarters of the chunks are relevant.
- 0.5: about half of the chunks are relevant.
- 0.25: about a quarter of the chunks are relevant.
- 0.0: no chunk is relevant.

Give brief reasoning first, then a score between 0 and 1.

## context_recall_llm

You are a strict evaluator. Judge whether the CONTEXT contains all the information needed to produce the REFERENCE answer to the QUESTION.

Question: {question}

Reference answer:
{reference}

Context:
{context}

Scoring anchors:
- 1.0: every fact in the reference answer can be found in the context.
- 0.75: nearly all reference facts are present; one minor fact is missing.
- 0.5: about half of the reference facts are present.
- 0.25: only a small part of the reference is present.
- 0.0: none of the reference facts are present in the context.

Give brief reasoning first, then a score between 0 and 1.
