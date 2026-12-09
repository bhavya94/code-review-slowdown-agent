"""The GraphQL queries. They ask for numbers, times, logins and file paths only.

No query asks for a title, a body or comment text. The parser drops the file paths after it sets two flags.
"""

PULL_REQUESTS = """
query($owner: String!, $name: String!, $after: String) {
  rateLimit { cost remaining resetAt }
  repository(owner: $owner, name: $name) {
    hasIssuesEnabled
    pullRequests(first: 50, after: $after, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number isDraft state createdAt updatedAt mergedAt closedAt additions deletions changedFiles
        author { __typename login }
        timelineItems(first: 10, itemTypes: [READY_FOR_REVIEW_EVENT, CONVERT_TO_DRAFT_EVENT]) {
          nodes {
            __typename
            ... on ReadyForReviewEvent { createdAt }
            ... on ConvertToDraftEvent { createdAt }
          }
        }
        reviews(first: 100) {
          pageInfo { hasNextPage endCursor }
          nodes { id state submittedAt author { __typename login } }
        }
        files(first: 100) { totalCount nodes { path } }
      }
    }
  }
}
"""

ISSUES = """
query($owner: String!, $name: String!, $after: String) {
  rateLimit { cost remaining resetAt }
  repository(owner: $owner, name: $name) {
    hasIssuesEnabled
    issues(first: 100, after: $after, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes { number createdAt updatedAt closedAt stateReason author { __typename login } }
    }
  }
}
"""

# The follow-up for a pull request with more than 100 reviews.
REVIEWS = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  rateLimit { cost remaining resetAt }
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviews(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { id state submittedAt author { __typename login } }
      }
    }
  }
}
"""
