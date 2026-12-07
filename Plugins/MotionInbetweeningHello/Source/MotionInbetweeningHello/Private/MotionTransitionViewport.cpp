#include "MotionTransitionViewport.h"
#include "MotionTransitionAnimInstance.h"
#include "MotionInbetweeningOutputData.h"
#include "Animation/AnimBlueprint.h"
#include "Animation/AnimSequence.h"
#include "Components/SkeletalMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/World.h"
namespace MotionInbetweening
{
void STransitionViewport::Construct(const FArguments&)
{
    Scene=MakeUnique<FPreviewScene>(FPreviewScene::ConstructionValues().SetCreatePhysicsScene(false));
    Component=NewObject<USkeletalMeshComponent>();Component->SetSkeletalMesh(LoadObject<USkeletalMesh>(nullptr,OutputMannyMeshPath));
    Component->SetAnimationMode(EAnimationMode::AnimationSingleNode);Component->VisibilityBasedAnimTickOption=EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
    Scene->AddComponent(Component,FTransform::Identity);
    Component->SetVisibility(false);
    SEditorViewport::Construct(SEditorViewport::FArguments());
}
TSharedRef<FEditorViewportClient> STransitionViewport::MakeEditorViewportClient()
{
    auto ViewClient=MakeShared<FEditorViewportClient>(nullptr,Scene.Get(),SharedThis(this));
    ViewClient->SetViewLocation(FVector(240,240,140));ViewClient->SetViewRotation(FRotator(-10,-135,0));ViewClient->SetViewMode(VMI_Lit);
    ViewClient->SetRealtime(true);ViewClient->EngineShowFlags.SetGrid(true);ViewClient->EngineShowFlags.SetSelectionOutline(false);
    return ViewClient;
}
void STransitionViewport::Tick(const FGeometry& G,double T,float Dt)
{
    SEditorViewport::Tick(G,T,Dt);
    if (!Component || !IsVisible()) return;
    if (Segments.Num())
    {
        SegmentTime += Dt;
        while (SegmentTime >= Segments[SegmentIndex].End && SegmentIndex + 1 < Segments.Num())
        {
            const float Remaining = SegmentTime - Segments[SegmentIndex].End;
            ++SegmentIndex;
            Component->SetAnimation(Segments[SegmentIndex].Clip.Get());
            SegmentTime = Segments[SegmentIndex].Start + Remaining;
        }
        SegmentTime = FMath::Min(SegmentTime, Segments[SegmentIndex].End);
        Component->SetPosition(SegmentTime, false);
        Component->TickAnimation(0.f, false);
    }
    else Component->TickAnimation(FMath::Min(Dt,0.25f),false);
    Component->RefreshBoneTransforms();
    Component->MarkRenderDynamicDataDirty();
}
bool STransitionViewport::PlayFullTransition(UAnimSequence* From, UAnimSequence* Bridge, UAnimSequence* To, int32 Exit, int32 Entry, bool bWithoutTransition)
{
    if (!From || !To || (!bWithoutTransition && !Bridge)) return false;
    const float ExitTime = Exit == INDEX_NONE ? From->GetPlayLength() : Exit / 30.f;
    const float EntryTime = Entry == INDEX_NONE ? 0.f : Entry / 30.f;
    if (ExitTime < 0 || ExitTime > From->GetPlayLength() + KINDA_SMALL_NUMBER ||
        EntryTime < 0 || EntryTime > To->GetPlayLength() ||
        (!bWithoutTransition && Bridge->GetPlayLength() <= 0)) return false;
    Segments.Reset();
    Segments.Add(FSegment{TStrongObjectPtr<UAnimSequence>(From), 0.f, ExitTime});
    if (!bWithoutTransition)
        Segments.Add(FSegment{TStrongObjectPtr<UAnimSequence>(Bridge), 0.f, Bridge->GetPlayLength()});
    Segments.Add(FSegment{TStrongObjectPtr<UAnimSequence>(To), EntryTime, To->GetPlayLength()});
    SegmentIndex = 0;
    SegmentTime = 0;
    Component->SetVisibility(true);
    Component->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    Component->SetAnimation(From);
    Component->Stop();
    Component->SetPosition(0.f, false);
    Invalidate();
    return true;
}
void STransitionViewport::SetBlueprint(UAnimBlueprint* BP)
{
    if(!BP||!BP->GeneratedClass)return;
    Segments.Reset();
    Component->SetVisibility(true);Component->SetAnimationMode(EAnimationMode::AnimationBlueprint);Component->SetAnimInstanceClass(BP->GeneratedClass);Component->InitAnim(true);Invalidate();
}
void STransitionViewport::SetClip(UAnimSequence* Clip)
{
    if(!Clip)return;Segments.Reset();Component->SetVisibility(true);Component->SetAnimationMode(EAnimationMode::AnimationSingleNode);Component->PlayAnimation(Clip,true);Invalidate();
}
void STransitionViewport::Clear()
{Segments.Reset();Component->SetAnimationMode(EAnimationMode::AnimationSingleNode);Component->SetAnimation(nullptr);Component->SetVisibility(false);Invalidate();}
void STransitionViewport::Request(FName Name)
{if(auto* Instance=Cast<UMotionTransitionAnimInstance>(Component->GetAnimInstance()))Instance->RequestMotion(Name);}
FString STransitionViewport::Status() const
{
    if (Segments.Num())
    {
        const TCHAR* Labels[] = {TEXT("출발 동작"), TEXT("생성 전환"), TEXT("도착 동작")};
        return FString::Printf(TEXT("%s · %s · %.2f초"), Segments.Num() == 2 ? TEXT("전환 없이 재생") : TEXT("전체 재생"), Labels[Segments.Num() == 2 && SegmentIndex == 1 ? 2 : SegmentIndex], SegmentTime);
    }
    if(!Component->IsVisible())return TEXT("동작이나 연결을 선택해 재생하거나, 생성 + ABP를 실행하세요.");
    if(auto* I=Cast<UMotionTransitionAnimInstance>(Component->GetAnimInstance()))return FString::Printf(TEXT("%s%s  |  %.2fs  |  %s"),*I->ActiveMotion.ToString(),I->bInTransition?*(TEXT(" -> ")+I->DestinationMotion.ToString()):TEXT(""),I->PlaybackTime,*I->PlaybackStatus);
    return TEXT("Clip preview. Select ABP preview to test motion requests.");
}
}
