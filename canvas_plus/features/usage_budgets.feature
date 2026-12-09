Feature: Per-user AI and Canvas budgets
  As a project maintainer, I want per-user limits on AI and Canvas operations
  so a single account cannot cause unbounded provider usage or degrade service for others.

  Scenario: A student who used their daily AI budget gets no more inference
    Given a student who has used their whole daily AI budget
    When the student asks for a study plan
    Then no request is sent to the AI provider
    And the student is told the daily AI limit and when it resets

  Scenario: Repeated Canvas page loads are throttled at the hourly limit
    Given a connected student who has used their whole hourly Canvas budget
    When the student opens their course hub
    Then Canvas is not contacted
    And the course hub says it cannot load courses right now

  Scenario: One student's spent budget does not affect another student
    Given another student has used their whole daily AI budget
    And a student with an assignment that needs an estimate
    When the student asks for a study plan
    Then a request is sent to the AI provider
