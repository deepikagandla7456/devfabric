mod db;
mod ai;
mod models;

use crate::ai::AIService;
use crate::db::Database;

pub struct AppState {
    pub db: Database,
    pub ai: AIService,
}

impl AppState {
    pub fn new() -> Self {
        Self {
            db: Database::new(),
            ai: AIService::new(),
        }
    }
}