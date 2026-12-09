from maa.agent.agent_server import AgentServer
from action.basics.ScreenShot import ScreenShot
from action.basics.PPOverride import PPOverride
from action.basics.ChainLoopCircuit import ChainLoopCircuit
from action.basics.SelectRole import SelectRole
from action.basics.ReadTeamRoster import ReadTeamRoster
from action.basics.SelectRoguelikeWork import SelectRoguelikeWork
from action.basics.ScanRoles import ScanRoles
from action.basics.PlanTeamAction import PlanTeam
from action.basics.ClearBoxCache import ClearBoxCache
from action.basics.NextCandidate import NextCandidate
from action.basics.ConsumeCage import ConsumeCage
from action.basics.Post_Stop import PostStop
from action.basics.Notice import Notice
from action.basics.RedmeeCode import RedeemCode
from action.basics.RedmeeCode import CheckRedeemCode
from action.basics.InterfaceZone.LoadRoiZone import LoadRoiZone
from action.basics.ResetCount import ResetCount
from action.basics.ClickAnchor import ClickAnchor
from action.basics.SiegePickRole import SiegePickRole

from action.combat.entry.runner import CombatRunner

from recognition.exclusives.CheckResolution import CheckResolution
from recognition.exclusives.AutoCounter import AutoCounter
from recognition.exclusives.NextStageRecognition import NextStageRecognition
from recognition.exclusives.MainStoryLatestLevel import MainStoryLatestLevel
from recognition.exclusives.BoxCacheFresh import BoxCacheFresh
from recognition.exclusives.ExpressionRecognition import ExpressionRecognition
from recognition.exclusives.CheckBlueZone import CheckBlueZone
from recognition.exclusives.CheckROIZoneCache import CheckROIZoneCache

from sink.resolution_check import AspectRatioChecker

@AgentServer.tasker_sink()
class Tasker_AspectRatioChecker(AspectRatioChecker):
    pass

@AgentServer.custom_action("LoadROIZone")
class Agent_LoadROIZone(LoadRoiZone):
    pass


@AgentServer.custom_recognition("CheckROIZoneCache")
class Agent_CheckROIZoneCache(CheckROIZoneCache):
    pass


@AgentServer.custom_recognition("CheckBlueZone")
class Agent_CheckBlueZone(CheckBlueZone):
    pass


@AgentServer.custom_recognition("BoxCacheFresh")
class Agent_BoxCacheFresh(BoxCacheFresh):
    pass


@AgentServer.custom_recognition("CheckRedeemCode")
class Agent_CheckRedeemCode(CheckRedeemCode):
    pass


@AgentServer.custom_action("RedeemCode")
class Agent_RedeemCode(RedeemCode):
    pass


@AgentServer.custom_action("Notice")
class Agent_Notice(Notice):
    pass


@AgentServer.custom_action("PostStop")
class Agent_PostStop(PostStop):
    pass


@AgentServer.custom_action("SiegePickRole")
class Agent_SiegePickRole(SiegePickRole):
    pass


@AgentServer.custom_recognition("NextStageRecognition")
class Agent_NextStageRecognition(NextStageRecognition):
    pass


@AgentServer.custom_recognition("MainStoryLatestLevel")
class Agent_MainStoryLatestLevel(MainStoryLatestLevel):
    pass


@AgentServer.custom_action("SelectRole")
class Agent_SelectRole(SelectRole):
    pass



@AgentServer.custom_action("ReadTeamRoster")
class Agent_ReadTeamRoster(ReadTeamRoster):
    pass


@AgentServer.custom_action("SelectRoguelikeWork")
class Agent_SelectRoguelikeWork(SelectRoguelikeWork):
    pass


@AgentServer.custom_action("ScanRoles")
class Agent_ScanRoles(ScanRoles):
    pass


@AgentServer.custom_action("PlanTeam")
class Agent_PlanTeam(PlanTeam):
    pass


@AgentServer.custom_action("ClearBoxCache")
class Agent_ClearBoxCache(ClearBoxCache):
    pass


@AgentServer.custom_action("NextCandidate")
class Agent_NextCandidate(NextCandidate):
    pass


@AgentServer.custom_action("ConsumeCage")
class Agent_ConsumeCage(ConsumeCage):
    pass


@AgentServer.custom_recognition("AutoCounter")
class Agent_AutoCounter(AutoCounter):
    pass


@AgentServer.custom_recognition("CheckResolution")
class Agent_CheckResolution(CheckResolution):
    pass


@AgentServer.custom_action("ChainLoopCircuit")
class Agent_ChainLoopCircuit(ChainLoopCircuit):
    pass


@AgentServer.custom_action("PPOverride")
class Agent_PPOverride(PPOverride):
    pass


@AgentServer.custom_action("ScreenShot")
class Agent_ScreenShot(ScreenShot):
    pass


@AgentServer.custom_recognition("ExpressionRecognition")
class Agent_ExpressionRecognition(ExpressionRecognition):
    pass


@AgentServer.custom_action("ResetCount")
class Agent_ResetCount(ResetCount):
    pass


@AgentServer.custom_action("CombatRunner")
class Agent_CombatRunner(CombatRunner):
    pass


@AgentServer.custom_action("ClickAnchor")
class Agent_ClickAnchor(ClickAnchor):
    pass
