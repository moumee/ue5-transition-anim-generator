#pragma once
#include "CoreMinimal.h"
#include "MotionInbetweeningMapping.h"
#include "MotionInbetweeningInference.h"
#include "Containers/Ticker.h"

class UAnimSequence;
class UAnimBlueprint;
namespace MotionInbetweening
{
struct FTransitionMotion
{
    FString Id, Name, Source, SourceStamp, Prepared, Input, InputHash, PreparationKey, Status, Error;
    FVector2D Position = FVector2D::ZeroVector;
    int32 Samples = 0;
};
struct FTransitionCandidate
{
    int32 ExitFrame = INDEX_NONE, EntryFrame = 0;
    int32 Timing = 0; // -1 delays the step, +1 advances it within the bridge.
    int32 StepErrors = 0;
    double VelocityMismatch = 0;
    bool bStopping = false;
    double FootChange = 0, PelvisChange = 0;
    double ContactTravel = 0, KneeChange = 0, RankCost = 0;
    int32 KneeFrame = 0;
    int32 ContactSteps = 0;
    FString FullResult, Playback, Preview, Job;
    double Cost() const { return RankCost; }
};
struct FTransitionConnection
{
    FString Id, From, To, FullResult, Playback, Preview, GenerationKey, Status, Error, Job;
    int32 Frames = 15, ExitFrame = INDEX_NONE, EntryFrame = 0;
    int32 Timing = 0;
    FString CandidatesKey;
    TArray<FTransitionCandidate> Candidates;
};
class FTransitionEditorModel : public TSharedFromThis<FTransitionEditorModel>
{
public:
    FString Id, Name = TEXT("Locomotion"), DefaultMotion, Blueprint, BlueprintKey, Message;
    TArray<FTransitionMotion> Motions;
    TArray<FTransitionConnection> Connections;
    FString SelectedMotion, SelectedConnection;
    uint32 Revision = 0;
    FSimpleDelegate OnChanged;
    FSimpleDelegate OnBlueprintReady;
    FTransitionEditorModel();
    ~FTransitionEditorModel();
    FTransitionMotion* Motion(const FString& Key);
    const FTransitionMotion* Motion(const FString& Key) const;
    FTransitionConnection* Connection(const FString& Key);
    bool AddMotions(const TArray<UAnimSequence*>& Assets);
    bool Connect(const FString& From, const FString& To);
    void ConnectAll();
    void RemoveSelected();
    void SetFrames(const FString& EdgeId, int32 Frames);
    bool RenameMotion(const FString& MotionId, const FString& NewName);
    void SetDefault(const FString& MotionId);
    void Touch();
    bool Save();
    bool Load(const FString& Path);
    void NewSet();
    FString SetPath() const;
    static FString SetsDirectory();
    FString OutputFolder() const;
    bool IsBusy() const { return bBusy; }
    bool Prepare();
    bool Generate();
    bool Recommend(const FString& EdgeId);
    bool ApplyCandidate(const FString& EdgeId, int32 Index);
    void Cancel();
    bool Tick(float Delta);
    bool IsPrepared(const FTransitionMotion& M) const;
    bool IsCurrent(const FTransitionConnection& E) const;
    bool BuildBlueprint(FString& Error);
    int32 MaximumFrames(FString& Reason) const;
    FString SettingsKey() const;
    FString EdgeKey(const FTransitionConnection& E) const;
    void SettingsChanged();
private:
    bool bBusy = false, bGenerate = false;
    enum class EWork { Idle, Mapping, Inference } Work = EWork::Idle;
    TArray<FString> PendingMotions, PendingEdges;
    FString ActiveId, ActiveDirectory, ActiveKey;
    FString RecommendationEdge, RecommendationKey;
    TArray<FIntPoint> AnchorPairs;
    TArray<FTransitionCandidate> GeneratedPairs;
    bool TickRecommendations();
    FString ConnectionInputKey(const FTransitionConnection& E) const;
    FString CandidateKey(const FTransitionConnection& E) const;
    FMappingOptions MappingOptions;
    FInferenceOptions InferenceOptions;
    FTSTicker::FDelegateHandle Ticker;
    bool Start(bool GenerateEdges);
    void Finish();
};

TArray<FIntPoint> FindStepAnchors(UAnimSequence& Source, UAnimSequence& Target, int32 Frames);
FString TransitionFileHash(const FString& Path);
FString TransitionSourceStamp(UAnimSequence* Asset);
UAnimSequence* PrepareTransitionMotion(UAnimSequence& Original, const FString& Folder, int32& Samples, FString& Error);
bool BuildTransitionConnection(UAnimSequence& Source, UAnimSequence& Destination, UAnimSequence& Full,
    int32 Frames, const FString& Folder, FString& Playback, FString& Preview, FString& Error,
    int32 ExitFrame = INDEX_NONE, int32 EntryFrame = 0, FTransitionCandidate* Metrics = nullptr, int32 Timing = 0);
UAnimBlueprint* BuildTransitionBlueprint(const FTransitionEditorModel& Set, FString& Error);
void OpenTransitionEditor();
void ShutdownTransitionEditor();
}
