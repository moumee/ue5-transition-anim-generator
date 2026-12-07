#include "MotionTransitionEditor.h"
#include "MotionInbetweeningOutputMapping.h"
#include "Animation/AnimSequence.h"

namespace MotionInbetweening
{
bool FTransitionEditorModel::Recommend(const FString& EdgeId)
{
    if (bBusy || IsMannyInputMappingRunning() || IsMannyInferenceRunning() || IsMannyOutputMappingRunning())
    { Message = TEXT("다른 작업이 진행 중입니다."); return false; }
    auto* Edge = Connection(EdgeId);
    if (!Edge) return false;
    const auto* Source = Motion(Edge->From);
    const auto* Target = Motion(Edge->To);
    if (!Source || !Target || !IsPrepared(*Source) || !IsPrepared(*Target))
    { Message = TEXT("두 동작을 먼저 변환하세요."); return false; }
    FString Reason;
    const int32 Max = MaximumFrames(Reason);
    if (!Reason.IsEmpty() || Edge->Frames < 5 || Edge->Frames > Max)
    { Message = Reason.IsEmpty() ? TEXT("현재 설정에 맞는 생성 프레임 수를 선택하세요.") : Reason; return false; }

    InferenceOptions = GetInferenceOptions();
    InferenceOptions.bOpenAsset = false;
    auto* From = LoadObject<UAnimSequence>(nullptr, *Source->Prepared);
    auto* To = LoadObject<UAnimSequence>(nullptr, *Target->Prepared);
    AnchorPairs = FindStepAnchors(*From, *To, Edge->Frames);
    GeneratedPairs.Reset();
    if (AnchorPairs.IsEmpty()) { Message = TEXT("No valid footfall anchors."); return false; }
    InferenceOptions.ExitFrame = AnchorPairs[0].X == Source->Samples-1 ? INDEX_NONE : AnchorPairs[0].X;
    InferenceOptions.EntryFrame = AnchorPairs[0].Y;
    InferenceOptions.TransitionFrames = Edge->Frames;
    if (!StartMannyInference(Source->Input, Target->Input, InferenceOptions, ActiveDirectory, Message))
        return false;

    RecommendationEdge = EdgeId;
    RecommendationKey = CandidateKey(*Edge);
    bBusy = true;
    Work = EWork::Inference;
    Message = TEXT("발 디딤 후보별 전환 생성 중");
    Ticker = FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateRaw(this, &FTransitionEditorModel::Tick), 0.1f);
    return true;
}

bool FTransitionEditorModel::TickRecommendations()
{
    if (IsMannyInferenceRunning()) return true;
    auto* Edge = Connection(RecommendationEdge);
    const auto* Source = Edge ? Motion(Edge->From) : nullptr;
    const auto* Target = Edge ? Motion(Edge->To) : nullptr;
    const auto& Result = GetLastInferenceResult();
    auto* Full = Result.bSuccess && Result.OutputDirectory == ActiveDirectory
        ? LoadObject<UAnimSequence>(nullptr, *Result.AssetPath) : nullptr;
    auto& Candidates = GeneratedPairs;
    if (!Source || !Target || !IsPrepared(*Source) || !IsPrepared(*Target) || RecommendationKey != CandidateKey(*Edge))
        Message = TEXT("입력이나 설정이 변경되었습니다. 다시 생성하세요.");
    else if (!Full)
        Message = Result.Error.IsEmpty() ? TEXT("전환 생성 결과를 확인할 수 없습니다.") : Result.Error;
    else
    {
        auto* From = LoadObject<UAnimSequence>(nullptr, *Source->Prepared);
        auto* To = LoadObject<UAnimSequence>(nullptr, *Target->Prepared);
        FString Error;
        const FIntPoint Pair = AnchorPairs[Candidates.Num()];
        FTransitionCandidate C;
        C.ExitFrame = Pair.X;
        C.EntryFrame = Pair.Y;
        if (BuildTransitionConnection(*From, *To, *Full, Edge->Frames,
            OutputFolder() / (TEXT("Edge_") + Edge->Id) / TEXT("Candidates"), C.Playback, C.Preview,
            Error, C.ExitFrame, C.EntryFrame, &C))
        {
            C.FullResult = Result.AssetPath;
            C.Job = ActiveDirectory;
            Candidates.Add(MoveTemp(C));
            if (Candidates.Num() < AnchorPairs.Num())
            {
                const auto Next = AnchorPairs[Candidates.Num()];
                InferenceOptions.ExitFrame = Next.X == Source->Samples-1 ? INDEX_NONE : Next.X;
                InferenceOptions.EntryFrame = Next.Y;
                if (StartMannyInference(Source->Input, Target->Input, InferenceOptions, ActiveDirectory, Error)) return true;
            }
        }
        if (Candidates.Num() == AnchorPairs.Num())
        {
            auto Loss = [](double A, double B) { return FMath::IsNearlyEqual(A, B) ? 0.5 : double(A > B); };
            for (auto& A : Candidates)
            {
                double Sum = 0;
                for (const auto& B : Candidates)
                {
                    if (&A == &B) continue;
                    Sum += Loss(A.KneeChange, B.KneeChange);
                    Sum += Loss(A.FootChange + A.PelvisChange / 5.0, B.FootChange + B.PelvisChange / 5.0);
                    Sum += A.ContactSteps && B.ContactSteps ? Loss(A.ContactTravel, B.ContactTravel) : 0.5;
                }
                A.RankCost = 100.0 * Sum / (3 * FMath::Max(1, Candidates.Num() - 1));
            }
            Candidates.StableSort([](const auto& A, const auto& B)
            {
                if (A.StepErrors != B.StepErrors) return A.StepErrors < B.StepErrors;
                // Compare velocity mismatch to the displayed 0.1 cm/frame resolution.
                const int32 VA = FMath::RoundToInt(A.VelocityMismatch * 10);
                const int32 VB = FMath::RoundToInt(B.VelocityMismatch * 10);
                return VA == VB ? A.Cost() < B.Cost() : VA < VB;
            });
            Edge->Candidates = MoveTemp(Candidates);
            Edge->CandidatesKey = RecommendationKey;
            Message = TEXT("발 디딤 후보별 전환 생성을 완료했습니다.");
        }
        else Message = Error;
    }
    RecommendationEdge.Reset();
    bBusy = false;
    Work = EWork::Idle;
    Ticker.Reset();
    Touch();
    return false;
}

bool FTransitionEditorModel::ApplyCandidate(const FString& EdgeId, int32 Index)
{
    auto* Edge = Connection(EdgeId);
    if (bBusy || !Edge || !Edge->Candidates.IsValidIndex(Index)) return false;
    const auto& C = Edge->Candidates[Index];
    if (CandidateKey(*Edge) != Edge->CandidatesKey || !IsPrepared(*Motion(Edge->From)) || !IsPrepared(*Motion(Edge->To))
        || !LoadObject<UAnimSequence>(nullptr, *C.Playback) || !LoadObject<UAnimSequence>(nullptr, *C.Preview))
    { Message = TEXT("후보 입력 또는 에셋이 변경되었습니다. 다시 생성하세요."); return false; }
    Edge->Timing = C.Timing; Edge->ExitFrame = C.ExitFrame; Edge->EntryFrame = C.EntryFrame;
    Edge->FullResult = C.FullResult; Edge->Playback = C.Playback; Edge->Preview = C.Preview; Edge->Job = C.Job;
    Edge->GenerationKey = EdgeKey(*Edge); Edge->Status = TEXT("Ready"); Edge->Error.Reset();
    BlueprintKey.Reset();
    FString Error;
    if (BuildBlueprint(Error))
    {
        Message = TEXT("선택한 후보를 연결과 ABP에 적용했습니다.");
        OnBlueprintReady.ExecuteIfBound();
    }
    else Message = TEXT("연결에 적용했습니다. ABP 생성 대기: ") + Error;
    Touch();
    return true;
}
}
