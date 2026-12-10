"""
Hawk/Dove Policy Scoring Schema.
Models Slide 19 & 20 Pydantic schema for central bank speech quantification,
including strict 21-point rubric, abstention gates, and ensemble provenance.
"""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field, model_validator


PolicyStance = Literal["too tight", "about right", "too loose"]
PolicyBias = Literal["easing", "neutral", "tightening"]
PolicyPace = Literal["standard", "faster/larger", "slowing", "n/a"]
PolicyNextMove = Literal["cut", "hold", "hike", "unclear"]


class EnsembleProvenance(BaseModel):
    """Metadata tracking prompt version, execution mode, models evaluated, and escalation path."""
    prompt_version: str = Field("hawk_dove_v1.0", description="Version of scoring prompt used")
    mode: str = Field("llm_ensemble", description="Execution mode: 'llm_ensemble' or 'heuristic_offline'")
    pass1_model_a: Optional[str] = Field(None, description="Active fast model A identifier")
    pass1_score_a: Optional[int] = Field(None, description="Score from model A")
    pass1_model_b: Optional[str] = Field(None, description="Active fast model B identifier")
    pass1_score_b: Optional[int] = Field(None, description="Score from model B")
    escalated: bool = Field(False, description="Whether row required escalation to Pass 2")
    escalation_reason: Optional[str] = Field(None, description="Trigger rule if escalated")
    pass2_model: Optional[str] = Field(None, description="Active flagship arbiter model identifier")
    pass2_score: Optional[int] = Field(None, description="Score from arbiter model")
    score_range: Optional[int] = Field(None, description="Absolute difference between pass1 scores")


class HawkDoveScoreExtract(BaseModel):
    """
    Structured extraction quantifying central bank speech / minute / testimony into
    a calibrated -10 (dovish) to +10 (hawkish) policy stance score.
    """
    speaker_name: str = Field(
        ..., description="Name of policy maker e.g. 'Jerome H. Powell', 'Lorie K. Logan'"
    )
    institution: Literal["Fed", "ECB", "BoE", "BoJ", "SNB", "RBA", "BOC", "Other"] = Field(
        ..., description="Central bank institution"
    )
    date: str = Field(
        ..., description="Date of communication in YYYY-MM-DD format"
    )
    event_type: Literal["speech", "testimony", "press_conference", "minutes", "interview", "statement"] = Field(
        ..., description="Type of communication document"
    )
    expresses_conjuncture_view: bool = Field(
        ..., description="ABSTENTION GATE: True if speaker expresses a view on current/future economic conditions or policy stance; False if purely educational/retrospective"
    )
    key_phrases: List[str] = Field(
        default_factory=list, description="Verbatim quote snippets that justify the policy stance assessment"
    )
    reasoning: Optional[str] = Field(
        None, description="Detailed 2-3 sentence logical breakdown justifying the score assignment"
    )
    stance: Optional[PolicyStance] = Field(
        None, description="Assessment of current monetary policy level: 'too tight', 'about right', 'too loose'"
    )
    next_move: Optional[PolicyNextMove] = Field(
        None, description="Expected next interest rate direction: 'cut', 'hold', 'hike', 'unclear'"
    )
    bias: Optional[PolicyBias] = Field(
        None, description="Directional risk bias: 'easing', 'neutral', 'tightening'"
    )
    pace: Optional[PolicyPace] = Field(
        None, description="Preferred adjustment pace: 'standard', 'faster/larger', 'slowing', 'n/a'"
    )
    score: Optional[int] = Field(
        None, ge=-10, le=10, description="Calibrated policy stance score on -10 to +10 integer scale. None if abstaining."
    )
    confidence: Optional[float] = Field(
        None, ge=0.0, le=1.0, description="Model self-reported confidence in score assignment"
    )
    ensemble: Optional[EnsembleProvenance] = Field(
        default=None, description="Ensemble and provenance execution metadata"
    )

    @model_validator(mode="after")
    def validate_abstention_consistency(self):
        """If model abstains (no conjuncture view), score must be None."""
        if not self.expresses_conjuncture_view:
            self.score = None
            self.stance = None
            self.next_move = None
            self.bias = None
            self.pace = None
        elif self.score is None:
            # If conjuncture view is true, score must be provided
            self.score = 0
        return self
