import React, { act } from 'react';
import {expect, describe, jest, it, beforeEach} from '@jest/globals';
import {fireEvent} from '@testing-library/dom';
import api from "../api";
import {render, screen} from './custom_testing_lib/custom-testing-lib'
import "@testing-library/jest-dom"
import AddInventoryModal from "../components/inventory/AddInventoryModal";
import {MockInventoryContextProvider} from "./mock_context_providers/MockInventoryContextProvider";
import {MockInventoryValidationContextProvider} from "./mock_context_providers/MockInventoryValidationContextProvider";
import {MockErrorsContextProvider} from "./mock_context_providers/MockErrorsContextProvider";

function renderModal(){
    return render(
        <MockErrorsContextProvider>
            <MockInventoryContextProvider>
                <MockInventoryValidationContextProvider>
                    <AddInventoryModal/>
                </MockInventoryValidationContextProvider>
            </MockInventoryContextProvider>
        </MockErrorsContextProvider>
    )
}

const sleep = ms => new Promise(r => { setTimeout(r, ms); });

jest.mock("../api", () => ({
    __esModule: true,
    default: {
        get: jest.fn(),
        post: jest.fn(),
        interceptors: {
            response: { use: jest.fn() },
        },
    },
}))

describe("AddInventoryModal", () => {
    beforeEach(() => {
        api.get.mockReset();
        api.post.mockReset();
    });

    it("Test wrong host and group name and no community string",  async() => {
        api.get.mockResolvedValueOnce({data:[]});
        await act( async () => renderModal());

        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const hostButton = screen.getByDataTest("sc4snmp:form:inventory-type-host");
        const groupButton = screen.getByDataTest("sc4snmp:form:inventory-type-group");
        const addressInput = screen.getByRole("textbox", {name: "Host"});
        const communityInput = screen.getByRole("textbox", {name: "Community"});
        expect(screen.getByRole("radiogroup", {name: "Host/Group"})).toContainElement(hostButton);
        expect(screen.getByRole("radiogroup", {name: "Smart Profiles enabled"})).toBeInTheDocument();


        fireEvent.change(addressInput, {target: {value: "1.2.3.4"}})
        fireEvent.click(hostButton);
        fireEvent.click(submitButton);
        await sleep(10);


        expect(screen.queryByText("Address or host name can consist only of upper and lower english letters, " +
            "\" + \"numbers and three special characters: '-', '.' and '_'. No spaces are allowed.")).not.toBeInTheDocument();
        expect(screen.getByText("Community is required for SNMP v1 and v2c.")).toBeInTheDocument();

        fireEvent.change(communityInput, {target: {value: " "}});
        fireEvent.click(submitButton);
        expect(screen.getByText("Community is required for SNMP v1 and v2c.")).toBeInTheDocument();
        expect(screen.queryByText("Community contains unsupported characters.")).not.toBeInTheDocument();

        fireEvent.change(communityInput, {target: {value: "comm,pub"}});
        fireEvent.click(submitButton);
        expect(screen.getByText("Community contains unsupported characters.")).toBeInTheDocument();
        expect(api.post).not.toHaveBeenCalled();


        fireEvent.change(addressInput, {target: {value: "1.2. 3.4"}})
        fireEvent.change(communityInput, {target: {value: "public"}})
        fireEvent.click(submitButton);
        expect(screen.queryByText("Address or host name can consist only of upper and lower english letters, " +
            "\" + \"numbers and three special characters: '-', '.' and '_'. No spaces are allowed.")).toBeInTheDocument();
        expect(screen.queryByText("Community contains unsupported characters.")).not.toBeInTheDocument();

        fireEvent.click(groupButton);
        expect(screen.getByRole("textbox", {name: "Group"})).toBe(addressInput);
        fireEvent.click(submitButton);
        await sleep(10);

        expect(screen.queryByText("Group can consist only of upper and lower english letters, " +
            "\" + \"numbers and three special characters: '-', '.' and '_'. No spaces are allowed.")).toBeInTheDocument();
    })

    it("Test no address and walk interval below 1800", async () => {
        api.get.mockResolvedValueOnce({data:[]});
        await act( async () => renderModal());
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const hostButton = screen.getByDataTest("sc4snmp:form:inventory-type-host");
        const groupButton = screen.getByDataTest("sc4snmp:form:inventory-type-group");
        const addressInput = screen.getByDataTest('sc4snmp:form:group-ip-input').querySelector("input");
        const walkIntervalInput = screen.getByDataTest('sc4snmp:form:walk-interval-input').querySelector("input");

        fireEvent.change(addressInput, {target: {value: "group1"}})
        fireEvent.change(walkIntervalInput, {target: {value: 10}});
        fireEvent.click(hostButton);
        fireEvent.click(submitButton);
        await sleep(10);
        expect(screen.queryByText("Address or host name is required")).not.toBeInTheDocument();
        expect(screen.queryByText("Walk Interval number must be an integer in range 1800-604800.")).toBeInTheDocument();

        fireEvent.change(addressInput, {target: {value: ""}})
        fireEvent.change(walkIntervalInput, {target: {value: 1900}});
        fireEvent.click(submitButton);
        await sleep(10);
        expect(screen.queryByText("Address or host name is required")).toBeInTheDocument();
        expect(screen.queryByText("Walk Interval number must be an integer in range 1800-604800.")).not.toBeInTheDocument();

        fireEvent.click(groupButton)
        fireEvent.click(submitButton);
        await sleep(10);
        expect(screen.queryByText("Group is required")).toBeInTheDocument();
    })

    it("Test walk interval above 604800", async () => {
        api.get.mockResolvedValueOnce({data:[]});
        await act( async () => renderModal());
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const hostButton = screen.getByDataTest("sc4snmp:form:inventory-type-host");
        const addressInput = screen.getByDataTest('sc4snmp:form:group-ip-input').querySelector("input");
        const walkIntervalInput = screen.getByDataTest('sc4snmp:form:walk-interval-input').querySelector("input");

        fireEvent.change(addressInput, {target: {value: "group1"}})
        fireEvent.change(walkIntervalInput, {target: {value: 604801}});
        fireEvent.click(hostButton);
        fireEvent.click(submitButton);
        await sleep(10);
        expect(screen.queryByText("Walk Interval number must be an integer in range 1800-604800.")).toBeInTheDocument();
    })

    it("rejects out-of-range ports and numbers written in non-decimal forms", async () => {
        api.get.mockResolvedValueOnce({data:[]});
        await act( async () => renderModal());
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const portInput = screen.getByDataTest("sc4snmp:form:port-input").querySelector("input");

        fireEvent.change(screen.getByRole("textbox", {name: "Host"}), {target: {value: "192.0.2.1"}});
        fireEvent.change(screen.getByRole("textbox", {name: "Community"}), {target: {value: "public"}});
        ["0", "65536", "1e3", "161.0", "0xA1"].forEach((port) => {
            fireEvent.change(portInput, {target: {value: port}});
            fireEvent.click(submitButton);
            expect(screen.getByText("Port must be an integer from 1 to 65535.")).toBeInTheDocument();
        });

        expect(api.post).not.toHaveBeenCalled();
    })

    it.each([
        {inventoryType: "Host", address: "192.0.2.1", port: ""},
        {inventoryType: "Host", address: "192.0.2.1", port: "65535"},
        {inventoryType: "Group", address: "group1", port: ""},
    ])("sends $inventoryType port $port unchanged to Inventory", async ({inventoryType, address, port}) => {
        api.get.mockResolvedValueOnce({data:[]});
        api.post.mockResolvedValueOnce({data: "success"});
        await act( async () => renderModal());
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const portInput = screen.getByDataTest("sc4snmp:form:port-input").querySelector("input");

        fireEvent.click(screen.getByRole("radio", {name: inventoryType}));
        fireEvent.change(screen.getByRole("textbox", {name: inventoryType}), {target: {value: address}});
        const community = "  comm pub ";
        fireEvent.change(screen.getByRole("textbox", {name: "Community"}), {target: {value: community}});
        fireEvent.change(portInput, {target: {value: port}});
        await act(async () => fireEvent.click(submitButton));

        expect(api.post).toHaveBeenCalledWith("/inventory/add", expect.objectContaining({inventoryType, address, port, community}));
    })

    it("rejects invalid security engines and saves a mixed-case engine ID", async () => {
        api.get.mockResolvedValueOnce({data:[]});
        api.post.mockResolvedValueOnce({data: "success"});
        await act( async () => renderModal());
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const securityEngineInput = screen.getByDataTest("sc4snmp:form:security-engine-input").querySelector("input");
        const message = "Security engine must be 10 to 64 hexadecimal characters.";

        fireEvent.change(securityEngineInput, {target: {value: "a"}})
        fireEvent.click(submitButton);
        expect(screen.getByText(message)).toBeInTheDocument();

        fireEvent.change(securityEngineInput, {target: {value: "aaaabb2313njouoaoa22asd"}})
        fireEvent.click(submitButton);
        expect(screen.getByText(message)).toBeInTheDocument();

        fireEvent.click(screen.getByDataTest("sc4snmp:form:select-version"));
        await sleep(5);
        fireEvent.click(screen.getByDataTest("sc4snmp:form:version-3"));
        fireEvent.change(screen.getByRole("textbox", {name: "Host"}), {target: {value: "1.2.3.4"}});
        fireEvent.change(screen.getByRole("textbox", {name: "Secret"}), {target: {value: "test-secret"}});
        const securityEngine = "80000009030005300A0b0C";
        fireEvent.change(securityEngineInput, {target: {value: securityEngine}});
        await act(async () => fireEvent.click(submitButton));

        expect(api.post).toHaveBeenLastCalledWith("/inventory/add", expect.objectContaining({version: "3", securityEngine}));
    })

    it("requires a valid Secret for SNMPv3", async () => {
        api.get.mockResolvedValueOnce({data:[]});
        await act( async () => renderModal());
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");

        const versionButton = screen.getByDataTest("sc4snmp:form:select-version")
        fireEvent.click(versionButton)
        await sleep(5)
        const versionOptionButton = screen.getByDataTest("sc4snmp:form:version-3")
        fireEvent.click(versionOptionButton)
        await sleep(5)

        fireEvent.click(submitButton)
        await sleep(5)
        expect(screen.getByText("Secret is required for SNMP v3.")).toBeInTheDocument();

        fireEvent.change(screen.getByRole("textbox", {name: "Secret"}), {target: {value: "invalid secret"}});
        fireEvent.click(submitButton);
        expect(screen.getByText("Secret contains unsupported characters.")).toBeInTheDocument();
    })

    it("Test max OID to process is optional but validated when provided", async () => {
        api.get.mockResolvedValueOnce({data:[]});
        api.post.mockResolvedValue({data: "success"});
        await act( async () => renderModal());
        const submitButton = screen.getByDataTest("sc4snmp:form:submit-form-button");
        const hostButton = screen.getByDataTest("sc4snmp:form:inventory-type-host");
        const addressInput = screen.getByDataTest('sc4snmp:form:group-ip-input').querySelector("input");
        const communityInput = screen.getByDataTest('sc4snmp:form:community-input').querySelector("input");
        const maxOidToProcessInput = screen.getByDataTest('sc4snmp:form:max-oid-to-process-input').querySelector("input");

        // A successful submit resets the whole form, so address/community are
        // re-filled before each submit below rather than only once up front.
        fireEvent.click(hostButton);
        fireEvent.change(addressInput, {target: {value: "1.2.3.4"}})
        fireEvent.change(communityInput, {target: {value: "public"}})
        fireEvent.click(submitButton);
        await sleep(10);
        expect(screen.queryByText("Max OID to process must be a positive integer, or left empty to use the default.")).not.toBeInTheDocument();
        expect(api.post).toHaveBeenCalledWith("/inventory/add", expect.objectContaining({maxOidToProcess: ''}));

        fireEvent.change(addressInput, {target: {value: "1.2.3.4"}})
        fireEvent.change(communityInput, {target: {value: "public"}})
        fireEvent.change(maxOidToProcessInput, {target: {value: 0}});
        fireEvent.click(submitButton);
        await sleep(10);
        expect(screen.queryByText("Max OID to process must be a positive integer, or left empty to use the default.")).toBeInTheDocument();

        fireEvent.change(maxOidToProcessInput, {target: {value: 50}});
        fireEvent.click(submitButton);
        await sleep(10);
        expect(screen.queryByText("Max OID to process must be a positive integer, or left empty to use the default.")).not.toBeInTheDocument();
        expect(api.post).toHaveBeenCalledWith("/inventory/add", expect.objectContaining({maxOidToProcess: 50}));
    })
})
