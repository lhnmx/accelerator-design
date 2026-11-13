from accelerator_design.config import settings


def main() -> None:
    print("Accelerator Design Environment Initialized (OpenAI)")
    print(f"Model: {settings.openai_model}")
    print(f"OpenAI API Key: {'Configured (Present)' if settings.openai_api_key else 'Missing (Please set in .env)'}")
    print(f"Max Evaluations: {settings.max_candidate_evals}")
    print(f"Max Tokens: {settings.max_total_tokens}")
    print(f"Resource Cap (cells): {settings.resource_cap_cells}")
