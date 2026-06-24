import tweepy

BEARER_TOKEN = "AAAAAAAAAAAAAAAAAAAAAAyA8gEAAAAAqpmwyJJrWJyJcjzFYpCvxZv5HXk%3DPffht8bJOXUjU9BLUKOrM8zz2K650NVBfimAXO2YF8GEYPo2V2"

import tweepy

BEARER_TOKEN = "PASTE_YOUR_REAL_TOKEN_HERE"

client = tweepy.Client(bearer_token=BEARER_TOKEN)

def get_tweets(keyword="AI"):
    try:
        tweets = client.search_recent_tweets(
            query=keyword,
            max_results=5
        )

        data = []

        if tweets.data:
            for t in tweets.data:
                data.append(t.text)

        return data

    except Exception as e:
        print("Twitter Error:", e)
        return []