Feature: Generate a study plan from selected assignments
  As a student
  I want to generate a study plan from selected assignments
  So that I can see when to work on the assignments I chose

  Scenario: Student generates a plan for selected assignments
    Given a student on the availability page with selected eligible assignments and availability
    When they generate a plan from the availability page
    And they select the day of the generated sessions
    Then the availability page shows availability, the assignment table, and selected study sessions
    And the availability page has no study session for the unselected assignment

  Scenario: Student tries to generate a plan without selecting assignments
    Given a student on the availability page with selected eligible assignments and availability
    When they generate a plan without selecting assignments
    Then they are told to select at least one assignment

  @prompt-injection
  Scenario: Out-of-scope model proposals fail without saving a plan
    Given a student with an adversarial assignment and availability
    When the provider returns repeated out-of-scope proposals for the selected assignment
    Then the planning failure is safe and no plan or sessions are saved

  @prompt-injection
  Scenario: An adversarial model notice is not displayed
    Given a student with an adversarial assignment and availability
    When the provider returns a valid session with an adversarial notice
    Then the generated session is visible and the model notice is not displayed