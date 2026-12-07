Feature: Try what-if scores
  As a student, I want to see my grade update as I try scores on ungraded assignments,
  so that I know what I need before grades post.

  Scenario: The sandbox starts from my real grades
    Given my course has graded and ungraded assignments
    When I open the grade sandbox
    Then my graded assignments are locked at my real scores
    And my ungraded assignments start at full marks
    And I see my Canvas grade next to the sandbox grade

  Scenario Outline: The sandbox agrees with Canvas
    Given my graded course <kind>
    When I open the grade sandbox
    Then the sandbox grade equals my Canvas grade

    Examples:
      | kind                                                  |
      | weights its categories                                |
      | is graded by total points                             |
      | has a category with no assignments yet                |
      | has an excused assignment                             |
      | has an assignment that doesn't count toward my grade  |
      | gave me 12 out of 10 on an assignment                 |
      | has an extra credit assignment worth 0 points         |

  Scenario: Try a score
    Given my course has graded and ungraded assignments
    And I have opened the grade sandbox
    When I lower an ungraded assignment's score
    Then the sandbox grade and that category's total drop
    And that assignment is marked as changed

  Scenario: Instructor hides the course total
    Given my instructor hides the course total
    When I open the grade sandbox
    Then I see "Your instructor isn't showing a course total"

  Scenario: Course with no assignments yet
    Given my course has no assignments in Canvas
    When I open the grade sandbox
    Then I see "No assignments in Canvas yet"
    And the sandbox grade shows a dash

  Scenario Outline: The sandbox can't open
    Given <situation>
    When I open the grade sandbox
    Then I see "<message>"

    Examples:
      | situation                             | message                                        |
      | the course isn't in my current list   | Course not found                               |
      | I'm not a student in the course       | The Grade Simulator is only for students       |
      | Canvas can't send my assignments      | Unable to load your grades. Please try again.  |
