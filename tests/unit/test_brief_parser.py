from video_director.batches import SourceChunk
from video_director.brief_parser import BriefParseResult, BriefParser, ParsedBriefItem


class FakeProvider:
    def __init__(self, failures: int = 0, wrong_locator: bool = False) -> None:
        self.failures = failures
        self.wrong_locator = wrong_locator
        self.calls = 0

    def structured(self, schema_type, instructions, text, image_paths):
        self.calls += 1
        if self.calls <= self.failures:
            raise ValueError("invalid structured output")
        locator = "paragraph:999" if self.wrong_locator else text.split("\n", 1)[0]
        return BriefParseResult(
            items=[
                ParsedBriefItem(
                    source_locator=locator,
                    source_excerpt="粉色吹风机 HD01",
                    sku="",
                    product_name="粉色吹风机",
                    model_number="HD01",
                    creative_request="户外场景",
                )
            ]
        )


def test_free_form_parser_retains_source_locator() -> None:
    parser = BriefParser(FakeProvider(), max_retries=2, max_items=200)
    briefs, issues = parser.parse([SourceChunk(source_locator="paragraph:0", text="粉色吹风机")])
    assert issues == []
    assert briefs[0].source_locator == "paragraph:0"
    assert briefs[0].raw_fields == {"source_text": "粉色吹风机"}


def test_failed_chunk_retries_then_becomes_local_issue() -> None:
    provider = FakeProvider(failures=3)
    parser = BriefParser(provider, max_retries=2, max_items=200)
    briefs, issues = parser.parse([SourceChunk(source_locator="paragraph:0", text="坏片段")])
    assert briefs == []
    assert issues[0].source_locator == "paragraph:0"
    assert provider.calls == 3


def test_model_cannot_return_an_unrelated_source_locator() -> None:
    parser = BriefParser(FakeProvider(wrong_locator=True), max_retries=0, max_items=200)
    briefs, issues = parser.parse([SourceChunk(source_locator="paragraph:0", text="内容")])
    assert briefs == []
    assert issues[0].code == "structured_parse_failed"
