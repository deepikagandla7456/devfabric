mod cli;
mod config;
mod commands;
mod ai_client;

use anyhow::Result;

fn main() -> Result<()> {
    cli::run()
}