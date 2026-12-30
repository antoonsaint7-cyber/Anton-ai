from app.site_discovery import candidate_task_pages


def test_candidate_task_pages_keeps_only_same_origin_task_links():
    snapshot = {
        "url": "https://example.com/home",
        "links": [
            {"text": "Available tasks", "href": "https://example.com/tasks"},
            {"text": "Surveys", "href": "https://example.com/work/surveys#top"},
            {"text": "External jobs", "href": "https://other.example/jobs"},
            {"text": "Log out tasks", "href": "https://example.com/logout"},
            {"text": "About", "href": "https://example.com/about"},
        ],
    }

    assert candidate_task_pages(snapshot) == [
        "https://example.com/tasks",
        "https://example.com/work/surveys",
    ]


def test_candidate_task_pages_caps_scan_and_rejects_invalid_base():
    links = [
        {"text": f"Task {i}", "href": f"https://example.com/tasks/{i}"}
        for i in range(12)
    ]
    assert len(candidate_task_pages({"url": "https://example.com", "links": links}, 99)) == 8
    assert candidate_task_pages({"url": "not-a-url", "links": links}) == []
