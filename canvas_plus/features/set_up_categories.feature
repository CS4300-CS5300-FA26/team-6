Feature: Set up my categories
  As a student whose weights are buried in the syllabus, I want to set up my course's
  categories, so that the sandbox is graded the way my class is.

  Background:
    Given my course has graded and ungraded assignments
    And I have opened the grade sandbox

  Scenario Outline: Add a category
    When I add <category>
    Then <result>

    Examples:
      | category                                                      | result                                            |
      | a "Participation" category worth 10% with an assignment in it | the sandbox grade uses its weight                 |
      | an empty category                                             | it's marked "Empty: not counted"                  |
      | a 16th category                                               | I'm told the limit is 15                          |
      | a category named like one I already have                      | I'm told there's already a category by that name  |
      | a category with a name over 80 characters                     | I'm told names are 1 to 80 characters             |
      | a category worth "abc" percent                                | I'm told weights are a number from 0 to 100       |

  Scenario Outline: Edit a category
    When I <change> a category
    Then <result>

    Examples:
      | change                | result                                                                               |
      | rename                | it shows the new name                                                                |
      | change the weight of  | the sandbox grade uses the new weight                                                |
      | turn off              | it's greyed out, its assignments can't be changed, and the sandbox grade ignores it  |
      | turn back on          | assignments I turned off one by one stay off                                         |

  Scenario Outline: Move an assignment
    When I <move>
    Then <result>

    Examples:
      | move                                         | result                                                |
      | move an assignment to a different category   | the sandbox grade uses that category's weight for it  |
      | move the last assignment out of a category   | that category is marked "Empty: not counted"          |
      | reset an assignment after moving it          | it's back in its Canvas category                      |

  Scenario Outline: Delete a category
    When I delete a category with <contents>
    Then <result>

    Examples:
      | contents                  | result                                                  |
      | only made-up assignments  | it and its made-up assignments are gone                 |
      | nothing in it             | it's gone until I reset the sandbox                     |
      | Canvas assignments        | I'm told to move them or turn the category off instead  |

  Scenario: Deleting asks first
    When I go to delete a category
    Then I'm asked to confirm, and told a Canvas category comes back when I reset the sandbox or one of its assignments

  Scenario Outline: Weights that don't add to 100
    Given my weights add up to <total>
    Then I see "Weights add to <total>%"
    And <result>

    Examples:
      | total | result                                        |
      | 80    | the sandbox grade scales the weights to 100%  |
      | 105   | the extra 5% counts as extra credit           |

  Scenario: Weights that add to 100
    Given my weights are 33.33%, 33.33%, and 33.34%
    Then I see no weights note

  Scenario Outline: Switch between total points and weights
    When I switch the course to <mode>
    Then <result>

    Examples:
      | mode          | result                                         |
      | total points  | the sandbox grade ignores category weights     |
      | weights again | my weights are where I left them               |

  Scenario: Reset the sandbox
    Given I changed my categories
    When I reset the sandbox
    Then I'm asked to confirm first
    And my categories and grading mode are back to what Canvas has
