SAMPLE_WORDS = [
    {"surface": "聞く", "reading": "きく", "meaning": "to listen, to ask", "pos": "Verb"},
    {"surface": "美味しい", "reading": "おいしい", "meaning": "delicious", "pos": "i-Adj"},
    {"surface": "本", "reading": "ほん", "meaning": "book", "pos": "Noun"},
    {"surface": "読む", "reading": "よむ", "meaning": "to read", "pos": "Verb"},
    {"surface": "友達", "reading": "ともだち", "meaning": "friend", "pos": "Noun"},
    {"surface": "食べる", "reading": "たべる", "meaning": "to eat", "pos": "Verb"},
    {"surface": "映画", "reading": "えいが", "meaning": "movie", "pos": "Noun"},
    {"surface": "書く", "reading": "かく", "meaning": "to write", "pos": "Verb"},
]

SAMPLE_GRAMMAR = [
    {
        "name": "Progressive て-form",
        "pattern": "〜ている / 〜ています",
        "notes": "Ongoing action or resulting state",
        "example": "音楽を聞いています",
        "active": True,
    },
    {
        "name": "Embedded sentences",
        "pattern": "[plain clause] + noun",
        "notes": "Modify a noun with a full clause before it",
        "example": "この本を書いた人",
        "active": True,
    },
    {
        "name": "Want to (〜たい)",
        "pattern": "verb stem + たい",
        "notes": "Express what you want to do",
        "example": "美味しいものを食べたいです",
        "active": True,
    },
    {
        "name": "Linking actions (〜て)",
        "pattern": "verb て-form + verb",
        "notes": "Do one action and then another",
        "example": "映画を見てご飯を食べる",
        "active": True,
    },
]
