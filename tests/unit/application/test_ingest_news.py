from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from libs.domain.services.embedding_service import EmbeddingService
from services.ingest.src.application.ingest_news import IngestNews
from services.ingest.src.infrastructure.services.rss_parser import UndatedArticleError
from libs.domain.entities.article import Article
from tests.factories.source_factory import SourceFactory


@pytest.mark.asyncio
async def test_ingest_skips_rss_entries_without_publication_dates():
    source = SourceFactory.build()
    source_repository = Mock(find_by_name=AsyncMock(return_value=source))
    article_repository = Mock(find_by_link=AsyncMock())
    news_group_repository = Mock(find_recent=AsyncMock())
    rss_parser = Mock(
        parse_feed=Mock(return_value=[{"title": "Undated story"}]),
        entry_to_article=Mock(side_effect=UndatedArticleError("missing date")),
    )
    embedding_service = Mock(spec=EmbeddingService)

    ingest = IngestNews(
        source_repository=source_repository,
        article_repository=article_repository,
        news_group_repository=news_group_repository,
        rss_parser=rss_parser,
        embedding_service=embedding_service,
    )

    await ingest.execute("Example", "https://example.com/feed", source.bias)

    article_repository.find_by_link.assert_not_awaited()
    embedding_service.generate_embedding.assert_not_called()


@pytest.mark.asyncio
async def test_ingest_skips_expired_rss_entries_before_lookup_or_analysis():
    source = SourceFactory.build()
    source_repository = Mock(find_by_name=AsyncMock(return_value=source))
    article_repository = Mock(find_by_link=AsyncMock())
    news_group_repository = Mock(find_recent=AsyncMock())
    expired_article = Article.new(
        title="Old story",
        link="https://example.com/old-story",
        source_id=source.id,
        published_at=datetime.now(timezone.utc) - timedelta(days=8),
    )
    rss_parser = Mock(
        parse_feed=Mock(return_value=[{"title": "Old story"}]),
        entry_to_article=Mock(return_value=expired_article),
    )
    embedding_service = Mock(spec=EmbeddingService)

    ingest = IngestNews(
        source_repository=source_repository,
        article_repository=article_repository,
        news_group_repository=news_group_repository,
        rss_parser=rss_parser,
        embedding_service=embedding_service,
    )

    await ingest.execute("Example", "https://example.com/feed", source.bias)

    article_repository.find_by_link.assert_not_awaited()
    embedding_service.generate_embedding.assert_not_called()
    news_group_repository.find_recent.assert_not_awaited()


@pytest.mark.asyncio
async def test_ingest_reuses_new_group_across_feeds_with_one_recent_query():
    source = SourceFactory.build()
    articles = Mock(find_by_link=AsyncMock(return_value=None), save=AsyncMock())
    groups = Mock(find_recent=AsyncMock(return_value=[]), save=AsyncMock(),
                  find_by_topic_hash=AsyncMock(return_value=None))
    parser = Mock(parse_feed=Mock(return_value=[{}]))
    parser.entry_to_article.side_effect = [
        Article.new(title=title, link=f"https://example.com/{i}", source_id=source.id,
                    published_at=datetime.now(timezone.utc))
        for i, title in enumerate(["First headline", "Similar headline"])
    ]
    embeddings = Mock(spec=EmbeddingService)
    embeddings.generate_embedding.return_value = [1.0]
    embeddings.calculate_similarity.return_value = 0.9
    ingest = IngestNews(Mock(find_by_name=AsyncMock(return_value=source)),
                        articles, groups, parser, embeddings)

    for name in ("First", "Second"):
        await ingest.execute(name, f"https://example.com/{name}", source.bias)

    groups.find_recent.assert_awaited_once_with(days=1)
    groups.save.assert_awaited_once()
    first, second = articles.save.await_args_list
    assert first.args[0].group_id == second.args[0].group_id == groups.save.await_args.args[0].id


@pytest.mark.asyncio
async def test_old_group_returned_by_topic_hash_is_not_a_similarity_candidate():
    from dataclasses import replace
    from libs.domain.entities.news_group import NewsGroup
    from libs.domain.value_objects.topic_hash import TopicHash

    old = replace(NewsGroup.new(TopicHash.from_title("Old headline"), embedding=[1.0]),
                  created_at=datetime.now(timezone.utc) - timedelta(days=2))
    groups = Mock(find_recent=AsyncMock(return_value=[]), save=AsyncMock(),
                  find_by_topic_hash=AsyncMock(side_effect=[old, None]))
    embeddings = Mock(spec=EmbeddingService)
    ingest = IngestNews(Mock(), Mock(), groups, Mock(), embeddings)

    assert await ingest._find_or_create_group_by_similarity("Old headline", [1.0]) == old
    other = await ingest._find_or_create_group_by_similarity("Another headline", [1.0])

    assert other.id != old.id
    embeddings.calculate_similarity.assert_not_called()
    groups.find_recent.assert_awaited_once_with(days=1)
