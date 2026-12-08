Feature: Account registration privacy

  Scenario: Registration feedback does not disclose whether a username is taken
    Given an account already exists for username "Alice"
    When a visitor registers with the available username "newstudent"
    And another visitor registers with the case-variant username "alice"
    Then both visitors receive equivalent next-step registration feedback
    And the existing "Alice" account keeps its original credentials
    And the new "newstudent" account can sign in
