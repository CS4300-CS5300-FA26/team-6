Feature: Account registration privacy

  Scenario: Registration feedback does not disclose whether a username is taken
    Given an account already exists for username "Alice"
    When a visitor registers with the available username "newstudent"
    And another visitor registers with the case-variant username "alice"
    Then both visitors receive equivalent next-step registration feedback
    And the existing "Alice" account keeps its original credentials
    And the new "newstudent" account can sign in

  Scenario: Failing the verification challenge blocks registration without disclosing taken usernames
    Given an account already exists for username "Alice"
    And a visitor has already made repeated registration attempts
    When the visitor submits a wrong verification answer for username "blockedstudent"
    Then no account is created for "blockedstudent"
    And the visitor is asked a new verification question without revealing whether the username is taken

  Scenario: Exceeding the registration attempt limit refuses further attempts
    Given a visitor has reached the registration attempt limit
    When the visitor tries to register with username "overlimituser"
    Then registration is refused for too many attempts
    And no account is created for "overlimituser"
