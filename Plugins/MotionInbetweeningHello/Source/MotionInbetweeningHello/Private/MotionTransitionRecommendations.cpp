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

    const int32 Last = Source->Samples - 1;
    // Retain at least ten context poses. Limit target trimming to the first 0.2 s.
    const int32 Early = FMath::Min(6, (Target->Samples - 1) / 4);
    Trials.Reset();
    for (int32 Exit : {Last, (9 + Last) / 2, 9})
    {
        for (int32 Entry : {0, Early})
        {
            if (Trials.ContainsByPredicate([&](const auto& C){ return C.ExitFrame == Exit && C.EntryFrame == Entry; })) continue;
            auto& Trial = Trials.AddDefaulted_GetRef();
            Trial.ExitFrame = Exit; Trial.EntryFrame = Entry;
        }
    }
    RecommendationEdge = EdgeId;
    RecommendationKey = CandidateKey(*Edge);
    NextTrial = 0;
    CompletedTrials.Reset();
    LastCandidateError.Reset();
    InferenceOptions = GetInferenceOptions();
    InferenceOptions.bOpenAsset = false;
    InferenceOptions.TransitionFrames = Edge->Frames;
    bBusy = true;
    Work = EWork::Idle;
    Ticker = FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateRaw(this, &FTransitionEditorModel::Tick), 0.1f);
    return true;
}

bool FTransitionEditorModel::TickRecommendations()
{
    auto* Edge = Connection(RecommendationEdge);
    auto* Source = Edge ? Motion(Edge->From) : nullptr;
    auto* Target = Edge ? Motion(Edge->To) : nullptr;
    if (!Source || !Target) { Cancel(); return false; }
    if (Work == EWork::Inference)
    {
        if (IsMannyInferenceRunning()) return true;
        const auto& Result = GetLastInferenceResult();
        auto& Trial = Trials[NextTrial - 1];
        auto* Full = Result.bSuccess && Result.OutputDirectory == ActiveDirectory
            ? LoadObject<UAnimSequence>(nullptr, *Result.AssetPath) : nullptr;
        auto* From = LoadObject<UAnimSequence>(nullptr, *Source->Prepared);
        auto* To = LoadObject<UAnimSequence>(nullptr, *Target->Prepared);
        FString Error;
        if (Full && From && To && BuildTransitionConnection(*From, *To, *Full, Edge->Frames,
            OutputFolder() / (TEXT("Edge_") + Edge->Id) / TEXT("Candidates"), Trial.Playback, Trial.Preview,
            Error, Trial.ExitFrame, Trial.EntryFrame, &Trial) && FMath::IsFinite(Trial.KneeChange) && FMath::IsFinite(Trial.ContactTravel)
            && FMath::IsFinite(Trial.FootChange) && FMath::IsFinite(Trial.PelvisChange))
        {
            Trial.FullResult = Result.AssetPath;
            Trial.Job = ActiveDirectory;
            CompletedTrials.Add(Trial);
        }
        else LastCandidateError = !Result.Error.IsEmpty() ? Result.Error : (!Error.IsEmpty() ? Error : TEXT("후보 결과 확인 실패"));
        Work = EWork::Idle;
    }

    while (NextTrial < Trials.Num())
    {
        const auto& Trial = Trials[NextTrial++];
        InferenceOptions.ExitFrame = Trial.ExitFrame;
        InferenceOptions.EntryFrame = Trial.EntryFrame;
        FString Error;
        if (StartMannyInference(Source->Input, Target->Input, InferenceOptions, ActiveDirectory, Error))
        {
            Work = EWork::Inference;
            Message = FString::Printf(TEXT("후보 생성 %d/%d · 출발 %d → 도착 %d"), NextTrial, Trials.Num(), Trial.ExitFrame, Trial.EntryFrame);
            return true;
        }
        LastCandidateError = Error;
    }

    if (RecommendationKey != CandidateKey(*Edge) || !IsPrepared(*Source) || !IsPrepared(*Target))
    {
        Edge->Candidates.Reset();
        Message = TEXT("입력이나 설정이 변경되었습니다. 다시 생성하세요.");
    }
    else
    {
        const int32 Successful = CompletedTrials.Num();
        // Compare three equally weighted measures within this edge. Ties and missing
        // contact evidence contribute half a loss, so airborne poses gain no free win.
        auto Loss = [](double A, double B) { return FMath::IsNearlyEqual(A, B) ? 0.5 : double(A > B); };
        for (auto& A : CompletedTrials)
        {
            double Sum = 0;
            for (const auto& B : CompletedTrials)
            {
                if (&A == &B) continue;
                Sum += Loss(A.KneeChange, B.KneeChange);
                Sum += Loss(A.FootChange + A.PelvisChange / 5.0, B.FootChange + B.PelvisChange / 5.0);
                Sum += A.ContactSteps && B.ContactSteps ? Loss(A.ContactTravel, B.ContactTravel) : 0.5;
            }
            A.RankCost = Successful > 1 ? 100.0 * Sum / (3 * (Successful - 1)) : 50.0;
        }
        CompletedTrials.StableSort([](const auto& A, const auto& B){ return A.Cost() < B.Cost(); });
        if (Successful > 0)
        {
            CompletedTrials.SetNum(FMath::Min(3, Successful));
            Edge->Candidates = MoveTemp(CompletedTrials);
            Edge->CandidatesKey = RecommendationKey;
        }
        Message = FString::Printf(TEXT("후보 생성 %d/%d 성공."), Successful, Trials.Num());
        if (!LastCandidateError.IsEmpty()) Message += TEXT(" 최근 오류: ") + LastCandidateError;
    }
    RecommendationEdge.Reset(); Trials.Reset(); CompletedTrials.Reset();
    bBusy = false; Ticker.Reset();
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
    Edge->ExitFrame = C.ExitFrame; Edge->EntryFrame = C.EntryFrame;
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
