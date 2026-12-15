CATEGORY_CATALOG = {
    "ai_tech": {
        "label": "AI & Technology",
        "keywords": ["ai", "llm", "artificial intelligence", "openai", "anthropic", "google", "software", "model", "robotics", "agent"],
    },
    "chips_hardware": {
        "label": "Chips & Semiconductors",
        "keywords": ["semiconductor", "chip", "gpu", "nvidia", "tsmc", "intel", "amd", "foundry", "processor", "hardware"],
    },
    "politics_policy": {
        "label": "Politics & Policy",
        "keywords": ["government", "parliament", "election", "minister", "policy", "law", "congress", "senate", "diplomacy", "treaty"],
    },
    "climate_energy": {
        "label": "Climate & Energy",
        "keywords": ["climate", "emissions", "carbon", "renewable", "solar", "warming", "energy", "environment", "weather", "cop"],
    },
    "sports": {
        "label": "Sports",
        "keywords": ["cricket", "football", "soccer", "match", "tournament", "olympics", "nba", "f1", "tennis", "championship", "coach"],
    },
    "business_economy": {
        "label": "Business & Economy",
        "keywords": ["market", "stocks", "inflation", "gdp", "economy", "rbi", "fed", "bank", "earnings", "trade", "tariff", "startup"],
    },
    "science_space": {
        "label": "Science & Space",
        "keywords": ["nasa", "space", "rocket", "quantum", "physics", "biology", "telescope", "planet", "study", "scientists"],
    },
    "cybersecurity": {
        "label": "Cybersecurity",
        "keywords": ["cyber", "breach", "ransomware", "malware", "hack", "vulnerability", "zero-day", "phishing", "security"],
    },
}

DEFAULT_SOURCES = [
    # AI, Tech & Chips
    {"name": "The Verge", "type": "rss", "category": "ai_tech", "url": "https://www.theverge.com/rss/index.xml", "credibility": 0.80},
    {"name": "Ars Technica", "type": "rss", "category": "ai_tech", "url": "https://feeds.arstechnica.com/arstechnica/index", "credibility": 0.86},
    {"name": "MIT Technology Review", "type": "rss", "category": "ai_tech", "url": "https://www.technologyreview.com/feed/", "credibility": 0.92},
    {"name": "NYT Technology", "type": "nyt", "category": "ai_tech", "url": "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml", "credibility": 0.90},
    {"name": "Hacker News (Top)", "type": "hn", "category": "ai_tech", "url": "https://hacker-news.firebaseio.com/v0/topstories.json", "credibility": 0.75},
    {"name": "arXiv CS.AI & CL", "type": "arxiv", "category": "ai_tech", "url": "http://export.arxiv.org/api/query?search_query=cat:cs.AI+OR+cat:cs.CL&sortBy=submittedDate&sortOrder=descending&max_results=20", "credibility": 0.95},
    {"name": "Two Minute Papers (Video)", "type": "youtube_rss", "category": "ai_tech", "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCbfYPyITQ-7l4upoX8nvctg", "credibility": 0.82},
    {"name": "GDELT Doc 2.0", "type": "gdelt", "category": "chips_hardware", "url": "https://api.gdeltproject.org/api/v2/doc/doc?query=AI%20OR%20semiconductor%20OR%20cybersecurity&mode=artlist&maxrecords=25&format=json", "credibility": 0.72},
    # Politics, World & Strategic
    {"name": "BBC News (World)", "type": "rss", "category": "politics_policy", "url": "https://feeds.bbci.co.uk/news/world/rss.xml", "credibility": 0.90},
    {"name": "BBC Politics", "type": "rss", "category": "politics_policy", "url": "https://feeds.bbci.co.uk/news/politics/rss.xml", "credibility": 0.90},
    {"name": "The Guardian Politics", "type": "rss", "category": "politics_policy", "url": "https://www.theguardian.com/politics/rss", "credibility": 0.88},
    {"name": "NPR News", "type": "rss", "category": "politics_policy", "url": "https://feeds.npr.org/1001/rss.xml", "credibility": 0.88},
    {"name": "Al Jazeera", "type": "rss", "category": "politics_policy", "url": "https://www.aljazeera.com/xml/rss/all.xml", "credibility": 0.82},
    {"name": "The Hindu (National)", "type": "rss", "category": "politics_policy", "url": "https://www.thehindu.com/news/national/feeder/default.rss", "credibility": 0.88},
    {"name": "PIB India (Official Gov)", "type": "rss", "category": "politics_policy", "url": "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3", "credibility": 0.94},
    {"name": "India Strategic & Vantage (News)", "type": "rss", "category": "politics_policy", "url": "https://news.google.com/rss/search?q=Firstpost+Vantage+OR+Palki+Sharma+OR+India+geopolitics&hl=en-IN&gl=IN&ceid=IN:en", "credibility": 0.78},
    {"name": "DW News (Video)", "type": "youtube_rss", "category": "politics_policy", "url": "https://www.youtube.com/feeds/videos.xml?channel_id=UCknLrEdhRCp1aegoMqRaCZg", "credibility": 0.88},
    # Climate & Science
    {"name": "BBC Science & Environment", "type": "rss", "category": "climate_energy", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "credibility": 0.91},
    {"name": "The Guardian Environment", "type": "rss", "category": "climate_energy", "url": "https://www.theguardian.com/uk/environment/rss", "credibility": 0.88},
    {"name": "NASA Breaking News", "type": "rss", "category": "science_space", "url": "https://www.nasa.gov/rss/dyn/breaking_news.rss", "credibility": 0.96},
    # Business & Economy
    {"name": "BBC Business", "type": "rss", "category": "business_economy", "url": "https://feeds.bbci.co.uk/news/business/rss.xml", "credibility": 0.90},
    {"name": "The Hindu Business", "type": "rss", "category": "business_economy", "url": "https://www.thehindu.com/business/feeder/default.rss", "credibility": 0.88},
    # Sports
    {"name": "BBC Sport", "type": "rss", "category": "sports", "url": "https://feeds.bbci.co.uk/sport/rss.xml", "credibility": 0.92},
    {"name": "The Hindu Sport", "type": "rss", "category": "sports", "url": "https://www.thehindu.com/sport/feeder/default.rss", "credibility": 0.89},
    {"name": "ESPN Top Headlines", "type": "rss", "category": "sports", "url": "https://www.espn.com/espn/rss/news", "credibility": 0.88},
]
