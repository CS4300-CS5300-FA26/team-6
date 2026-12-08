Feature: Search Canvas course content
  As a student
  I want to search modules, pages, and announcements
  So that I can find relevant course content using keywords

  Background:
    Given I am an authenticated course content search student

  Scenario: Search by module name
    Given an indexed module named "Software Testing"
    When I search course content for "testing"
    Then I should see "Software Testing" as a "Module" result

  Scenario: Search by page title
    Given an indexed page named "Recursion Review" with body "Study course material"
    When I search course content for "recursion"
    Then I should see "Recursion Review" as a "Page" result

  Scenario: Search by page body
    Given an indexed page named "Study Guide" with body "Review binary search algorithms"
    When I search course content for "binary"
    Then I should see "Study Guide" as a "Page" result

  Scenario: Search by announcement title
    Given an indexed announcement named "Midterm Reminder" with message "Bring your calculator"
    When I search course content for "midterm"
    Then I should see "Midterm Reminder" as an "Announcement" result

  Scenario: Search by announcement message
    Given an indexed announcement named "Exam Instructions" with message "Study vulnerability scoring"
    When I search course content for "vulnerability"
    Then I should see "Exam Instructions" as an "Announcement" result

  Scenario: Search returns multiple content types
    Given an indexed assignment named "Testing Assignment"
    And an indexed module named "Testing Module"
    And an indexed page named "Testing Page" with body "Study course material"
    And an indexed announcement named "Testing Reminder" with message "Prepare for class"
    When I search course content for "testing"
    Then I should see "Testing Assignment" as an "Assignment" result
    And I should see "Testing Module" as a "Module" result
    And I should see "Testing Page" as a "Page" result
    And I should see "Testing Reminder" as an "Announcement" result

  Scenario: Module names are searched independently
    Given an indexed module named "Week Five"
    And an indexed page named "Study Guide" with body "Review recursion"
    When I search course content for "recursion"
    Then I should see "Study Guide" as a "Page" result
    And I should not see "Week Five" in course content search results

  Scenario: Search results link directly to Canvas
    Given an indexed module named "Software Testing"
    When I search course content for "testing"
    Then the "Software Testing" result should open in Canvas in a new tab

  Scenario: Deleted Canvas content disappears from search results
    Given an indexed module named "Software Testing"
    When I search course content for "testing"
    Then I should see "Software Testing" as a "Module" result
    When Canvas no longer returns the indexed course content
    And I search course content for "testing"
    Then I should not see "Software Testing" in course content search results

  Scenario: Content from inactive courses disappears from search results
    Given an indexed module named "Software Testing"
    When I search course content for "testing"
    Then I should see "Software Testing" as a "Module" result
    When Canvas reports that I have no active courses
    And I search course content for "testing"
    Then I should not see "Software Testing" in course content search results

  Scenario: No course content matches the search keyword
    Given an indexed module named "Software Testing"
    When I search course content for "unmatchedkeyword"
    Then I should see a course content no-results message for "unmatchedkeyword"
    And I should not see "Software Testing" in course content search results