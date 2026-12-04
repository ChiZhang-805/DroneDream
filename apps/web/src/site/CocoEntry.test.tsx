import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { CocoEntry } from "./CocoEntry";
import { askCoCo } from "./cocoClient";
vi.mock("./cocoClient", () => ({ askCoCo: vi.fn() }));
function Widget(){const[open,setOpen]=useState(false);return <CocoEntry open={open} locale="en" onOpen={()=>setOpen(true)} onClose={()=>setOpen(false)} onAccount={()=>{}} onRecovery={()=>{}} initialPrivacy={false}/>;}
beforeEach(()=>vi.clearAllMocks());
describe("CoCo floating consultant",()=>{
  it("opens in place, remains nonmodal and returns focus on Escape",()=>{
    render(<Widget/>);const launcher=screen.getByRole("button",{name:"Ask CoCo"});fireEvent.click(launcher);
    expect(screen.getByRole("dialog",{name:"CoCo"})).not.toHaveAttribute("aria-modal","true");
    fireEvent.keyDown(screen.getByRole("dialog"),{key:"Escape"});expect(screen.queryByRole("dialog")).not.toBeInTheDocument();expect(launcher).toHaveFocus();
  });
  it("shows real service answer, bold points, sources and follow-up buttons",async()=>{
    vi.mocked(askCoCo).mockResolvedValue({answer:"Use **Universal** to start.",sources:[{title:"Products",url:"https://getdronedream.com/product/"}],followUps:["How do I install?","What is SIM?"]});
    render(<Widget/>);fireEvent.click(screen.getByRole("button",{name:"Ask CoCo"}));fireEvent.click(screen.getByRole("button",{name:"Which edition should I start with?"}));
    expect(await screen.findByText("Universal",{selector:"strong"})).toBeInTheDocument();expect(screen.getByRole("link",{name:"Products"})).toHaveAttribute("href","https://getdronedream.com/product/");
    fireEvent.click(screen.getByRole("button",{name:"What is SIM?"}));await waitFor(()=>expect(askCoCo).toHaveBeenCalledTimes(2));expect(vi.mocked(askCoCo).mock.calls[1][1]).toHaveLength(1);
  });
  it("keeps question on failure, does not invent a reply, preserves chat when collapsed",async()=>{
    vi.mocked(askCoCo).mockRejectedValue(new Error("Temporarily unavailable"));render(<Widget/>);fireEvent.click(screen.getByRole("button",{name:"Ask CoCo"}));
    fireEvent.change(screen.getByLabelText("Ask CoCo"),{target:{value:"Help me install"}});fireEvent.click(screen.getByRole("button",{name:"Send question"}));
    expect(await screen.findByRole("alert")).toHaveTextContent("Temporarily unavailable");expect(screen.getByLabelText("Ask CoCo")).toHaveValue("Help me install");expect(within(screen.getByRole("log")).queryByText("CoCo")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button",{name:"Close CoCo"}));fireEvent.click(screen.getByRole("button",{name:"Ask CoCo"}));expect(screen.getByLabelText("Ask CoCo")).toHaveValue("Help me install");
  });
});
