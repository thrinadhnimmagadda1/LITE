"""Shared keyword normalization, arXiv query construction and local filtering."""
import re

EQUIVALENTS = (
    ('ml', 'machine learning'),
    ('llm', 'llms', 'large language model', 'large language models'),
    ('nlp', 'natural language processing'),
    ('rag', 'retrieval augmented generation', 'retrieval-augmented generation'),
    ('ai', 'artificial intelligence'),
)


def equivalent_terms(term):
    term = normalize_terms([term])[0]
    return list(next((group for group in EQUIVALENTS if term in group), (term,)))


def expanded_query(terms, match_mode='all'):
    """OR true equivalents without silently broadening ML into all of AI."""
    if match_mode not in {'all', 'any'}:
        raise ValueError('match_mode must be all or any.')
    groups = [equivalent_terms(term) for term in normalize_terms(terms)]
    operator = ' AND ' if match_mode == 'all' else ' OR '
    query = operator.join('(' + ' OR '.join(
        f'(ti:"{alias}" OR abs:"{alias}")' for alias in group
    ) + ')' for group in groups)
    return query, groups


def matches_expanded(title, abstract, terms, match_mode='all'):
    matches = [matches_keywords(title, abstract, equivalent_terms(term), match_mode='any')
               for term in normalize_terms(terms)]
    return (all if match_mode == 'all' else any)(matches) if matches else True


def normalize_terms(terms):
    if not isinstance(terms, list) or not all(isinstance(term, str) for term in terms):
        raise ValueError('Search terms must be a list of text keywords or phrases.')
    cleaned = list(dict.fromkeys(re.sub(r'\s+', ' ', term.replace('"', '').replace('\\', '')).strip().lower() for term in terms))
    cleaned = [term for term in cleaned if term]
    if len(cleaned) > 20 or any(len(term) > 120 for term in cleaned):
        raise ValueError('Use up to 20 keywords, with no more than 120 characters each.')
    return cleaned


def keyword_query(terms, optional=None, match_mode='all'):
    if match_mode not in {'all', 'any'}:
        raise ValueError('match_mode must be all or any.')
    def group(words, operator):
        return '(' + f' {operator} '.join(f'(ti:"{word}" OR abs:"{word}")' for word in words) + ')'
    parts = ['cat:cs.AI']
    if terms:
        parts.append(group(normalize_terms(terms), 'AND' if match_mode == 'all' else 'OR'))
    if optional:
        parts.append(group(normalize_terms(optional), 'OR'))
    return ' AND '.join(parts)


def matches_keywords(title, abstract, terms, optional=None, match_mode='all'):
    if match_mode not in {'all', 'any'}:
        raise ValueError('match_mode must be all or any.')
    fields = [re.sub(r'\s+', ' ', text or '').lower() for text in [title, abstract]]
    def contains(term):
        plural = 's?' if re.fullmatch(r'[a-z]{2,}', term) and not term.endswith('s') else ''
        pattern = r'(?<!\w)' + re.escape(term) + plural + r'(?!\w)'
        return any(re.search(pattern, field) for field in fields)
    required = normalize_terms(terms)
    main = (all if match_mode == 'all' else any)(contains(term) for term in required) if required else True
    return main and (any(contains(term) for term in normalize_terms(optional)) if optional else True)
