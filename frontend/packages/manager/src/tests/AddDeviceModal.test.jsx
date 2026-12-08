import React, {act} from "react";
import {expect, describe, it, jest, beforeEach} from "@jest/globals";
import {fireEvent} from "@testing-library/dom";
import api from "../api";
import {render, screen} from "./custom_testing_lib/custom-testing-lib";
import {MockGroupContextProvider} from "./mock_context_providers/MockGroupContextProvider";
import {MockErrorsContextProvider} from "./mock_context_providers/MockErrorsContextProvider";
import {MockInventoryValidationContextProvider} from "./mock_context_providers/MockInventoryValidationContextProvider";
import AddDeviceModal from "../components/groups/AddDeviceModal";

jest.mock("../api", () => ({
    __esModule: true,
    default: {post: jest.fn()},
}));

function renderModal(){
    return render(
        <MockErrorsContextProvider>
            <MockGroupContextProvider>
                <MockInventoryValidationContextProvider>
                    <AddDeviceModal/>
                </MockInventoryValidationContextProvider>
            </MockGroupContextProvider>
        </MockErrorsContextProvider>
    )
}

describe("AddDeviceModal", () => {
    beforeEach(() => api.post.mockReset());

    it("validates address and community while preserving spaces in valid communities", async () => {
        api.post.mockResolvedValue({data: "success"});
        renderModal();

        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const addressInput = screen.getByRole("textbox", {name: "IP address"});
        const communityInput = screen.getByRole("textbox", {name: "Community"});
        expect(screen.getByText("IP address").control).toBe(addressInput);


        fireEvent.change(addressInput, {target: {value: "1.2.3.4"}})
        fireEvent.change(communityInput, {target: {value: ""}})
        fireEvent.click(submitButton);


        expect(screen.queryByText("Address or host name can consist only of upper and lower english letters, " +
            "\" + \"numbers and three special characters: '-', '.' and '_'. No spaces are allowed.")).not.toBeInTheDocument();
        expect(screen.getByText("Community is required for SNMP v1 and v2c.")).toBeInTheDocument();

        fireEvent.change(communityInput, {target: {value: " "}});
        fireEvent.click(submitButton);
        expect(screen.getByText("Community is required for SNMP v1 and v2c.")).toBeInTheDocument();
        expect(screen.queryByText("Community contains unsupported characters.")).not.toBeInTheDocument();


        fireEvent.change(addressInput, {target: {value: "1.2. 3.4"}})
        fireEvent.change(communityInput, {target: {value: "public"}})
        fireEvent.click(submitButton);
        expect(screen.queryByText("Address or host name can consist only of upper and lower english letters, " +
            "\" + \"numbers and three special characters: '-', '.' and '_'. No spaces are allowed.")).toBeInTheDocument();
        expect(screen.queryByText("Community contains unsupported characters.")).not.toBeInTheDocument();
        expect(api.post).not.toHaveBeenCalled();

        const community = "  comm pub ";
        fireEvent.change(addressInput, {target: {value: "1.2.3.4"}});
        fireEvent.change(communityInput, {target: {value: community}});
        await act(async () => fireEvent.click(submitButton));
        expect(api.post).toHaveBeenCalledWith("/devices/add", expect.objectContaining({community}));
    })

    it("Test no IPv4 and walk interval below 1800", () => {
        renderModal();
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const addressInput = screen.getByDataTest('sc4snmp:form:ip-input').querySelector("input");

        fireEvent.change(addressInput, {target: {value: ""}})
        fireEvent.click(submitButton);
        expect(screen.queryByText("Address or host name is required")).toBeInTheDocument();
    })

    it("rejects out-of-range and non-decimal ports", () => {
        renderModal();
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const portInput = screen.getByDataTest("sc4snmp:form:port-input").querySelector("input");

        ["65536", "1e3", "161.0", "0xA1"].forEach((port) => {
            fireEvent.change(portInput, {target: {value: port}});
            fireEvent.click(submitButton);
            expect(screen.getByText("Port must be an integer from 1 to 65535.")).toBeInTheDocument();
        });
    })

    it.each(["", "65535"])("saves a group device with inherited version and port %p", async (port) => {
        api.post.mockResolvedValue({data: "success"});
        renderModal();
        fireEvent.change(screen.getByRole("textbox", {name: "IP address"}), {target: {value: "192.0.2.1"}});
        fireEvent.change(screen.getByRole("textbox", {name: "Port"}), {target: {value: port}});
        fireEvent.click(screen.getByDataTest("sc4snmp:form:select-version"));
        fireEvent.click(await screen.findByRole("option", {name: "From inventory"}));
        await act(async () => fireEvent.click(screen.getByDataTest("sc4snmp:form:submit-form-button")));

        expect(api.post).toHaveBeenCalledWith("/devices/add", expect.objectContaining({
            address: "192.0.2.1", version: "", port, community: "", secret: "",
        }));
    })

    it("accepts mixed-case hex in the Security engine field", () => {
        renderModal();
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const securityEngineInput = screen.getByDataTest("sc4snmp:form:security-engine-input").querySelector("input");
        const message = "Security engine must be 10 to 64 hexadecimal characters.";

        fireEvent.change(securityEngineInput, {target: {value: "a"}})
        fireEvent.click(submitButton);
        expect(screen.getByText(message)).toBeInTheDocument();

        fireEvent.change(securityEngineInput, {target: {value: "aaaabb2313njouoaoa22asd"}})
        fireEvent.click(submitButton);
        expect(screen.getByText(message)).toBeInTheDocument();

        fireEvent.change(securityEngineInput, {target: {value: "80000009030005300A0b0C"}});
        fireEvent.click(submitButton);
        expect(screen.queryByText(message)).not.toBeInTheDocument();
        expect(screen.getByText("Address or host name is required")).toBeInTheDocument();
    })
})
