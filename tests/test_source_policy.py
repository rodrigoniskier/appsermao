import unittest
from unittest.mock import Mock

from exposibot.source_policy import (
    CLASSICAL,
    CONTEMPORARY,
    InsufficientSources,
    accept_result,
    classify_url,
    retrieve_reformed_sources,
    select_results,
)


def item(url, score=0.9, title="Resultado de teste", content=None):
    return {
        "url": url,
        "score": score,
        "title": title,
        "content": content or (
            "Trecho fictício suficientemente longo para simular a resposta de um buscador de documentos "
            "e a sua classificação pelo aplicativo. Este conteúdo não é uma citação real."
        ),
    }


CLASSIC_URL = "https://ccel.org/ccel/calvin/calcom38/calcom38.xii.i.html"
MODERN_URL = "https://rts.edu/resources/certainty-in-christ/"


class SourcePolicyTests(unittest.TestCase):
    def test_verified_classical_author_and_confessional_paths(self):
        for url in (
            CLASSIC_URL,
            "https://www.ccel.org/ccel/Calvin/calcom38.all.html",
            "https://ccel.org/ccel/c/calvin/calcom38/cache/calcom38.pdf#page=516",
            "https://www.ccel.org/c/calvin/comment3/comm_vol38/htm/TOC.htm",
            "https://www.ccel.org/ccel/owen/catechisms.v.v.html",
            "https://ccel.org/ccel/edwards/works1.html",
            "https://ccel.org/ccel/hodge/theology2/theology2.iii.vi.html",
            "https://www.ccel.org/ccel/henry/mhc6.Rev.i.html",
            "https://ccel.org/ccel/kuyper/holy_spirit/holy_spirit.iii.html",
            "https://www.ccel.org/ccel/bavinck/revelation.html",
            "https://www.ccel.org/ccel/watson/divinity.i.html",
            "https://opc.org/wcf.html",
            "https://opc.org/lc.html",
            "https://opc.org/sc.html",
            "https://www.ipb.org.br/content/Arquivos/Catecismo_Maior_de_Westminster.pdf#page=1",
        ):
            with self.subTest(url=url):
                self.assertEqual(classify_url(url)[0], CLASSICAL)

    def test_verified_contemporary_content_routes(self):
        for url in (
            MODERN_URL,
            "https://learn.ligonier.org/articles/historic-faith",
            "https://pt.ligonier.org/artigos/3-coisas-romanos/",
            "https://reformedforum.org/articles/five-solas-sola-fide",
            "https://opc.org/nh.html?article_id=1087",
            "https://www.wts.edu/academic-study/ctw/biblical-studies",
        ):
            with self.subTest(url=url):
                self.assertEqual(classify_url(url)[0], CONTEMPORARY)

    def test_denies_mixed_archives_unverified_content_and_adversarial_urls(self):
        for url in (
            "https://ccel.org/",
            "https://ccel.org/ccel/augustine/confessions",
            "https://ccel.org/ccel/s/schaff/hcc1/cache/hcc1.pdf",
            "https://ccel.org/ccel/calvin",
            "https://ccel.org/ccel/calvin/index.html",
            "https://ccel.org/ccel/calvin/about.htm",
            "https://ccel.org.evil.example/ccel/calvin/text",
            "https://evil.example/ccel/calvin/text",
            "https://evil.example@ccel.org/ccel/calvin/text",
            "https://ccel.org@evil.example/ccel/calvin/text",
            "https://images.ccel.org/ccel/calvin/text",
            "https://ccel.org:443/ccel/calvin/text",
            "https://ccel.org/ccel/calvin/../augustine/text",
            "https://ccel.org/ccel/calvin/%2e%2e/augustine/text",
            "https://ccel.org/ccel/calvin/%252e%252e/augustine/text",
            "https://ccel.org/ccel/calvin/%2F%2Fevil.example",
            "https://ccel.org/ccel/calvin/%5cfoo",
            "https://ccel.org/ccel/calvin/text?redirect=https%3A%2F%2Fevil.example",
            "https://ccel.org/ccel/calvin/text?queryID=1&redirect=evil",
            "https://ccel.org/ccel/calvin/text#<script>",
            "https://ccel.org/ccel/calvin/text\n",
            "http://ccel.org/ccel/calvin/text",
            "javascript:alert(1)",
            "https://learn.ligonier.org/about",
            "https://www.learn.ligonier.org/articles/historic-faith",
            "https://learn.ligonier.org/articles/",
            "https://reformedforum.org/shop/book",
            "https://opc.org/nh.html",
            "https://opc.org/qa.html?question_id=1",
            "https://thegospelcoalition.org/article/reformed",
            "https://puritanboard.com/forums/",
            "https://ipb.org.br/blog/administrativo",
            "https://rts.edu/about/beliefs",
            "https://rts.edu/resources/foo?next=https%3A%2F%2Fevil.example",
            "https://opc.org/nh.html?article_id=1&article_id=2",
        ):
            with self.subTest(url=url):
                self.assertIsNone(classify_url(url))

    def test_harmless_query_normalized_and_duplicates_removed(self):
        claims = [
            item(CLASSIC_URL + "?queryID=1&resultID=7", 0.7),
            item(CLASSIC_URL.replace("ccel.org", "www.ccel.org") + "?utm_source=test#section", 0.95),
            item("https://ccel.org/ccel/owen/catechisms.v.v.html", 0.9),
        ]
        result = select_results(claims, CLASSICAL)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].score, 0.95)
        self.assertNotIn("utm_", result[0].url)
        self.assertNotIn("queryID", result[0].url)

    def test_no_title_excerpt_or_relevance_means_no_evidence(self):
        for value in (
            {**item(CLASSIC_URL), "score": float("nan")},
            {**item(CLASSIC_URL), "score": True},
            {**item(CLASSIC_URL), "score": "0.9"},
            {**item(CLASSIC_URL), "score": None},
            item(CLASSIC_URL, score=0.2),
            {**item(CLASSIC_URL), "title": None},
            {**item(CLASSIC_URL), "content": ""},
            item(CLASSIC_URL, content="Fragmento."),
            item(MODERN_URL),
            None,
        ):
            with self.subTest(value=value):
                self.assertIsNone(accept_result(value, CLASSICAL))

    def test_retrieval_separate_categories_and_defensive_filter_even_if_provider_ignores(self):
        client = Mock()
        client.search.side_effect = [
            {"results": [item(CLASSIC_URL), item("https://evil.example/classic")]},
            {"results": [item(MODERN_URL), item(CLASSIC_URL)]},
        ]
        corpus = retrieve_reformed_sources(client, "Romans 8 exegesis")
        self.assertEqual([s.category for s in corpus], [CLASSICAL, CONTEMPORARY])
        self.assertEqual([s.url for s in corpus], [CLASSIC_URL, MODERN_URL])
        self.assertEqual(client.search.call_count, 2)
        first, second = [c.kwargs for c in client.search.call_args_list]
        self.assertNotEqual(first["include_domains"], second["include_domains"])
        self.assertEqual(first["include_domains_mode"], "restrict")
        self.assertEqual(first["search_depth"], "basic")
        self.assertFalse(first["include_answer"])
        self.assertFalse(first["include_raw_content"])
        self.assertFalse(first["auto_parameters"])
        self.assertEqual(first["timeout"], 15)

    def test_fallback_to_roots_preserves_same_local_path_rules(self):
        client = Mock()
        client.search.side_effect = [
            {"results": [item("https://ccel.org/ccel/augustine/confessions")]},
            {"results": [item(CLASSIC_URL)]},
            {"results": [item("https://reformedforum.org/shop/book")]},
            {"results": [item(MODERN_URL)]},
        ]
        result = retrieve_reformed_sources(client, "Romans 8")
        self.assertEqual(len(result), 2)
        self.assertEqual(client.search.call_count, 4)
        self.assertIn("ccel.org", client.search.call_args_list[1].kwargs["include_domains"])
        self.assertIn("rts.edu", client.search.call_args_list[3].kwargs["include_domains"])

    def test_missing_category_fails_closed_no_uncurated_context(self):
        client = Mock()
        client.search.side_effect = [
            {"results": [item(CLASSIC_URL)]},
            {"results": [item("https://evil.example/modern")]},
            {"results": [item(CLASSIC_URL)]},
        ]
        with self.assertRaisesRegex(InsufficientSources, "Nenhuma análise foi gerada"):
            retrieve_reformed_sources(client, "Romans 8")
        self.assertEqual(client.search.call_count, 3)

    def test_search_failure_does_not_leak_sdk_error_and_no_retry(self):
        client = Mock()
        client.search.side_effect = RuntimeError("SECRET-EXAMPLE-TOKEN")
        with self.assertRaises(InsufficientSources) as raised:
            retrieve_reformed_sources(client, "Romans 8")
        self.assertNotIn("SECRET", str(raised.exception))
        self.assertEqual(client.search.call_count, 1)
