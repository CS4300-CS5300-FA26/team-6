Feature: Save my Grade Simulator setup
  As a student, I want my Grade Simulator setup saved, so that I don't redo it each visit.

  Scenario Outline: Save status
    Given I <state>
    Then I see "<status>"

    Examples:
      | state                          | status           |
      | changed my sandbox             | Unsaved changes  |
      | changed my sandbox and saved   | Saved            |

  Scenario: Come back to my setup
    Given I saved my setup
    When I open the grade sandbox later
    Then I see my saved setup

  Scenario: Reset to Canvas
    Given I have a saved setup
    When I reset to Canvas and confirm
    Then my saved setup is deleted and I see what Canvas has

  Scenario Outline: Canvas changes after I saved
    Given I saved my setup
    When Canvas <change>
    Then <result>

    Examples:
      | change                                   | result                                                     |
      | posts a real grade I had a what-if for   | my real grade replaces the what-if, locked, with a note    |
      | adds an assignment                       | it appears in its category at full marks                   |
      | removes an assignment I saved            | it's gone, with a note                                     |
      | changes a category's weight              | my weight is kept, with a note                             |

  Scenario: Canvas is down when I come back
    Given I saved my setup
    When Canvas can't send my assignments
    Then I see "Unable to load your grades. Please try again."
    And my saved setup is still there next time

  Scenario: My setup is mine
    Given another student saved a setup for the same course
    When I open the grade sandbox
    Then I don't see their setup
