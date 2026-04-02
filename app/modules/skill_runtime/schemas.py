from pydantic import BaseModel, Field


class SkillMessages(BaseModel):
    ask_name: str
    retry_ask_name: str
    confirm_helper: str
    success_template: str
    cancel_message: str
    expired_message: str
    empty_name_message: str


class SkillCardConfig(BaseModel):
    title: str
    subtitle: str
    input_label: str
    input_placeholder: str
    confirm_text: str
    cancel_text: str


class SkillActions(BaseModel):
    confirm_action: str
    cancel_action: str
    default_status: str = "ENABLED"


class SkillAIConfig(BaseModel):
    enabled: bool = True
    reply_prompt_hint: str = ""


class CreateProofTypeSkillDefinition(BaseModel):
    capability: str
    trigger_keywords: list[str] = Field(default_factory=list)
    initial_extract_patterns: list[str] = Field(default_factory=list)
    reply_extract_patterns: list[str] = Field(default_factory=list)
    states: dict[str, str]
    messages: SkillMessages
    card: SkillCardConfig
    actions: SkillActions
    ai: SkillAIConfig = Field(default_factory=SkillAIConfig)


class RuntimeSkillDocument(BaseModel):
    name: str
    description: str
    content: str
    definition: CreateProofTypeSkillDefinition
