from contextlib import closing

from sitrep import feeds, regional_analysis as ra, store


def article(origin, index):
    return f"""<rss><channel><item><title>A report</title>
<link>https://site.test/{index}</link><pubDate>1970-01-01T00:01:40Z</pubDate>
{origin}</item></channel></rss>""".encode()


def test_trace_copies(tmp_path):
    tags = ['<source url="https://wire.test/feed">Wire</source>',
            '<link rel="via" href="https://www.wire.test/item"/>',
            '<source><link href="https://other.test/"/></source>',
            '<source url="https://wire.test/?token=private">Private</source>']
    sources = []
    with closing(store.connect(tmp_path / 'events.db')) as db:
        for i, tag in enumerate(tags):
            source = dict(id='sample' + str(i), category='news', interval=300,
                          _feed='https://site.test/feed', _language='en')
            items = feeds._feed_events(source, {}, article(tag, i), 120)
            store.ingest(db, source, {}, items, 120)
            sources.append(source)
        rows = list(store.timeline(db, {}, sources, 120))
        assert len(rows) == 1
        result = {}
        ra._news(dict(events=rows), result)
        news = result['news']
        assert (news['reports'], news['origins'], news['unknown']) == (4, 2, 1)
        assert news['groups'][0]['origin'] == 'wire.test' and news['groups'][0]['count'] == 2
        assert 'private' not in str(news)
        store.review(db, rows[0]['id'], 'hidden', now=121)
        ra._news(dict(events=list(store.timeline(db, {}, sources, 122))), result)
        assert result['news']['reports'] == 3
