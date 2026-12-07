# web_search.py

def _ddg_search(query: str, max_results: int = 6) -> list[dict]:
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS

    results = []
    with DDGS() as ddgs:
        for r in ddgs.text(query, max_results=max_results):
            results.append({
                "title":   r.get("title",  ""),
                "snippet": r.get("body",   ""),
                "url":     r.get("href",   ""),
            })
    return results


def _format_ddg(query: str, results: list[dict]) -> str:
    if not results:
        return f"No results found for: {query}"

    lines = [f"Search results for: {query}\n"]
    for i, r in enumerate(results, 1):
        if r.get("title"):   lines.append(f"{i}. {r['title']}")
        if r.get("snippet"): lines.append(f"   {r['snippet']}")
        if r.get("url"):     lines.append(f"   {r['url']}")
        lines.append("")
    return "\n".join(lines).strip()

def _compare(items: list[str], aspect: str) -> str:
    all_results: dict[str, list] = {}
    failures = []
    for item in items:
        try:
            all_results[item] = _ddg_search(f"{item} {aspect}", max_results=3)
        except Exception as exc:
            all_results[item] = []
            failures.append(f"{item}: {exc}")

    lines = [f"Search sources for comparison — {aspect.upper()}"]
    for item in items:
        lines.append(f"\n{item}:")
        for result in all_results.get(item, []):
            if result.get("title"):
                lines.append(f"- {result['title']}")
            if result.get("snippet"):
                lines.append(f"  {result['snippet']}")
            if result.get("url"):
                lines.append(f"  {result['url']}")
        if not all_results.get(item):
            lines.append("  No search results were returned.")
    if failures:
        lines.append("\nSearch provider errors: " + "; ".join(failures))
    return "\n".join(lines)

def web_search(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    query  = params.get("query", "").strip()
    mode   = params.get("mode",  "search").lower().strip()
    items  = params.get("items", [])
    aspect = params.get("aspect", "general").strip() or "general"

    if not query and not items:
        return "Please provide a search query, sir."

    if items and mode != "compare":
        mode = "compare"

    if player:
        player.write_log(f"[Search] {query or ', '.join(items)}")

    print(f"[WebSearch] 🔍 Query: {query!r}  Mode: {mode}")
    if mode == "compare" and items:
        return _compare(items, aspect)

    try:
        results = _ddg_search(query)
    except Exception as exc:
        print(f"[WebSearch] Search provider failed: {type(exc).__name__}: {exc}")
        return f"Search failed because the search provider was unavailable: {exc}"
    print(f"[WebSearch] ✅ DDG: {len(results)} result(s); no AI search request made.")
    return _format_ddg(query, results)