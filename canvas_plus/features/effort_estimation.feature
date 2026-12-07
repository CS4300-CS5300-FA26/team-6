# Acceptance tests for Sprint 2 assignment effort estimation.

Feature: Assignment effort estimation

  # The application should estimate work when enough assignment data exists.
  Scenario: Application estimates effort for an assignment
    Given an assignment has enough information for an effort estimate
    When the application estimates the assignment effort
    Then an estimated amount of effort should be returned

  # Missing assignment information should fall back to manual entry.
  Scenario: Assignment does not contain enough information for an estimate
    Given the assignment is missing information needed for an effort estimate
    When the application attempts to estimate the assignment effort
    Then no automatic effort estimate should be created
    And the student can enter a manual estimate of 60 minutes
    And the manual effort estimate should be saved as 60 minutes

  #Student changes the effort manually
  Scenario: Student changes estimated effort through the manual entry form
    Given the student has an assignment with an estimated effort of 90 minutes
    When the student changes the effort estimate to 120 minutes through the edit page
    Then the new effort estimate should be saved as 120 minutes

  Scenario: Opening the effort page creates no saved local assignment effort data
    Given a signed-in student and a Canvas assignment with no saved local effort data
    When the student opens the effort estimate page
    Then the effort page should render successfully
    And no saved local assignment effort data should be created

  Scenario: Safe methods leave effort estimates unchanged
    Given a signed-in student and an existing local assignment with an effort estimate
    When the student sends HEAD and OPTIONS requests to the effort page
    Then the requests should render or describe the allowed effort page behavior
    And the existing estimate should remain unchanged

  Scenario: Unsupported methods are rejected without side effects
    Given a signed-in student and a Canvas assignment with no saved local effort data
    When the student sends PUT, PATCH, and DELETE requests to the effort page
    Then each unsupported request should return 405
    And unsupported methods should create no saved local assignment effort data

  Scenario: Opening an existing estimate page preserves the estimate
    Given a signed-in student and an existing local assignment with an effort estimate
    When the student opens the effort estimate page
    Then the effort page should render successfully
    And the existing estimate should remain unchanged

  Scenario: Student explicitly saves an automatic-estimation fallback manually
    Given a signed-in student and a Canvas assignment with no saved local effort data
    When the student submits an explicit manual effort estimate of 60 minutes
    Then the manual effort estimate should be saved as 60 minutes through the action

  Scenario: Student explicitly requests an automatic estimate
    Given a signed-in student and a Canvas assignment with no saved local effort data
    When the student submits an explicit automatic estimate request
    Then the automatic estimate should be saved once

  Scenario: Automatic estimation is unavailable and manual fallback remains available
    Given a signed-in student and a Canvas assignment with no saved local effort data
    When automatic estimation returns no result
    Then no automatic estimate should be saved
    And the manual effort estimate form should remain available

  Scenario: User reaches the automatic estimation quota
    Given a signed-in student who has used 20 automatic estimation calls
    And a Canvas assignment with no saved local effort data
    When the student submits an explicit automatic estimate request
    Then the automatic estimate should not be called
    And the student should see the automatic estimation limit

  Scenario: Quota usage cannot be checked when opening the effort page
    Given a signed-in student and a Canvas assignment with no saved local effort data
    When the student opens the effort estimate page while the quota store is unavailable
    Then the student should see that automatic estimation is unavailable
    And the manual effort estimate form should remain available
    And no saved local assignment effort data should be created

  Scenario: Quota usage cannot be recorded for an automatic estimate
    Given a signed-in student and a Canvas assignment with no saved local effort data
    When the student requests an automatic estimate while the quota store is unavailable
    Then the automatic estimate should not be called
    And the student should see that automatic estimation is unavailable
    And the manual effort estimate form should remain available
    And no saved local assignment effort data should be created
    When the student submits a manual estimate of 60 minutes while the quota store is unavailable
    Then the manual effort estimate should be saved as 60 minutes through the action
