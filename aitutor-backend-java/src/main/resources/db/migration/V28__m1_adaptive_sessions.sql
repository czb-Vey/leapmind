ALTER TABLE practice_questions
    ADD COLUMN owner_user_id BIGINT NULL,
    ADD KEY idx_practice_question_owner (owner_user_id);

CREATE TABLE practice_adaptive_sessions (
    id VARCHAR(64) NOT NULL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    state_json LONGTEXT NOT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_adaptive_user (user_id, updated_at),
    CONSTRAINT fk_adaptive_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
