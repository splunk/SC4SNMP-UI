import React, {useState, useCallback, useEffect} from 'react';
import Modal from '@splunk/react-ui/Modal';
import Number from '@splunk/react-ui/Number';
import Select from '@splunk/react-ui/Select';
import Multiselect from '@splunk/react-ui/Multiselect';
import Text from '@splunk/react-ui/Text';
import RadioBar from '@splunk/react-ui/RadioBar';
import Button from '@splunk/react-ui/Button';
import P from '@splunk/react-ui/Paragraph';
import { createDOMID } from '@splunk/ui-utils/id';
import api from "../../api";
import validateInventoryAndGroup from "../validation/ValidateInventoryAndGroup";
import {useInventoryContext} from "../../store/inventory-contxt";
import { StyledControlGroup, StyledFormSection, StyledModalBody, StyledModalHeader } from "../../styles/inventory/InventoryStyle";
import {useInventoryDevicesValidationContxt} from "../../store/inventory-devices-validation-contxt";
import { validationMessage } from "../../styles/ValidationStyles";
import ValidationGroup from "../validation/ValidationGroup";
import {useErrorsModalContext} from "../../store/errors-modal-contxt";


function AddInventoryModal() {
    const [initProfiles, setInitProfiles] = useState([]);
    const [inventoryTypeLabelId] = useState(() => createDOMID('inventory-type-label'));
    const [smartProfilesLabelId] = useState(() => createDOMID('smart-profiles-label'));
    const InvCtx = useInventoryContext();
    const ValCtx = useInventoryDevicesValidationContxt();
    const ErrCtx = useErrorsModalContext();

    const handleChangeAddress = useCallback((e, { value: val }) => {
        InvCtx.setAddress(val);
    }, [InvCtx]);

    const handleChangePort = useCallback((e, { value: val }) => {
        InvCtx.setPort(val);
    }, [InvCtx]);

    const handleChangeVersion = useCallback((e, { value: val }) => {
        InvCtx.setVersion(val);
        ValCtx.resetErrors('version');
    }, [InvCtx, ValCtx]);

    const handleChangeCommunity = useCallback((e, { value: val }) => {
        InvCtx.setCommunity(val);
    }, [InvCtx]);

    const handleChangeSecret = useCallback((e, { value: val }) => {
        InvCtx.setSecret(val);
    }, [InvCtx]);

    const handleChangeSecurityEngine = useCallback((e, { value: val }) => {
        InvCtx.setSecurityEngine(val);
    }, [InvCtx]);

    const handleChangeWalkInterval = useCallback((e, { value: val }) => {
        InvCtx.setWalkInterval(val);
    }, [InvCtx]);

    const handleChangeMaxOidToProcess = useCallback((e, { value: val }) => {
        InvCtx.setMaxOidToProcess(val);
    }, [InvCtx]);

    const handleChangeSmartProfiles = useCallback((e, { value: val }) => {
        InvCtx.setSmartProfiles(val);
    }, [InvCtx]);

    const handleChangeInventoryType = useCallback((e, { value: val }) => {
        InvCtx.setInventoryType(val)
    }, [InvCtx])

    const handleChange = (e, { values }) => {
        InvCtx.setProfiles(values);
    };

    useEffect(() => {
        let isMounted = true;
        api.get("/profiles/names")
        .then((response) => {
            if (isMounted) {
                setInitProfiles(response.data);
            }
        })
        return () => { isMounted = false }
    }, []);

    const postInventory = (inventoryObj) => {
        api.post("/inventory/add", inventoryObj)
            .then((response) => {
                if (response.data !== "success" && 'message' in response.data){
                    ErrCtx.setOpen(true);
                    ErrCtx.setErrorType("info");
                    ErrCtx.setMessage(response.data.message);
                }
                InvCtx.makeInventoryChange();
            })
            .catch((error) => {
                ErrCtx.setOpen(true);
                ErrCtx.setErrorType("error");
                ErrCtx.setMessage(error.response.data.message);
            })
    };

    const updateInventory = (inventoryObj, inventoryId) => {
        api.post(`/inventory/update/${inventoryId}`, inventoryObj)
            .then((response) => {
                if (response.data !== "success" && 'message' in response.data){
                    ErrCtx.setOpen(true);
                    ErrCtx.setErrorType("info");
                    ErrCtx.setMessage(response.data.message);
                }
                InvCtx.makeInventoryChange();
            })
            .catch((error) => {
                ErrCtx.setOpen(true);
                ErrCtx.setErrorType("error");
                ErrCtx.setMessage(error.response.data.message);
            })
    };

    const handleRequestClose = () => {
        ValCtx.resetAllErrors();
        InvCtx.resetFormData();
        InvCtx.setAddOpen(false);
        InvCtx.addModalToggle?.current?.focus(); // Must return focus to the invoking element when the modal closes
    };

    const handleApply = useCallback(
    () => {
        const inventoryObj = {
                inventoryType: InvCtx.inventoryType,
                address: InvCtx.address,
                port: InvCtx.port,
                version: InvCtx.version,
                community: InvCtx.community,
                secret: InvCtx.secret,
                securityEngine: InvCtx.securityEngine,
                walkInterval: InvCtx.walkInterval,
                maxOidToProcess: InvCtx.maxOidToProcess,
                profiles: InvCtx.profiles,
                smartProfiles: InvCtx.smartProfiles,
                initProfiles
            }
        const validation = validateInventoryAndGroup(inventoryObj)
        delete inventoryObj.initProfiles;

        if (validation[0]){
            // form is valid
            ValCtx.resetAllErrors();
            if (InvCtx.isEdit){
                updateInventory(inventoryObj, InvCtx.inventoryId)
            }else{
                postInventory(inventoryObj);
            }
            InvCtx.resetFormData();
            InvCtx.setAddOpen(false);
            InvCtx.addModalToggle?.current?.focus();
        }else{
            // form is invalid
            const errors = validation[1];
            for (const property in errors) {
                if (errors[property].length > 0){
                    ValCtx.setErrors(property, errors[property]);
                }else {
                    ValCtx.resetErrors(property);
                };
            };
        }

        },
        [InvCtx.inventoryType, InvCtx.address, InvCtx.port, InvCtx.version, InvCtx.community, InvCtx.secret, InvCtx.securityEngine, InvCtx.isEdit,
            InvCtx.walkInterval, InvCtx.maxOidToProcess, InvCtx.profiles, InvCtx.smartProfiles, InvCtx.setAddOpen, InvCtx.addModalToggle, InvCtx.inventoryId, initProfiles]
    );

    return (
        <div>
            <Modal onRequestClose={handleRequestClose} open={InvCtx.addOpen} returnFocus={InvCtx.addModalToggle} style={{ width: '700px' }}>
                <StyledModalHeader title={((InvCtx.isEdit) ? `Edit ${((InvCtx.inventoryType === "Host") ? "device" : "group")}` : "Add a new device/group")} />
                <StyledModalBody>
                    {
                        InvCtx.isEdit ? null :
                            <StyledFormSection>
                                <span id={inventoryTypeLabelId}>Host/Group</span>
                                <RadioBar
                                    data-test="sc4snmp:form:inventory-type"
                                    labelledBy={inventoryTypeLabelId}
                                    value={InvCtx.inventoryType}
                                    onChange={handleChangeInventoryType}
                                >
                                    <RadioBar.Option data-test="sc4snmp:form:inventory-type-host" value="Host" label="Host"/>
                                    <RadioBar.Option data-test="sc4snmp:form:inventory-type-group" value="Group" label="Group"/>
                                </RadioBar>
                            </StyledFormSection>
                    }

                    <StyledControlGroup labelWidth={140} label={((InvCtx.inventoryType === "Host") ? "Host" : "Group")}>
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:group-ip-input" value={InvCtx.address} onChange={handleChangeAddress} error={(!!(ValCtx.addressErrors))}/>
                            {((ValCtx.addressErrors) ? ValCtx.addressErrors.map((el) => <P data-test="sc4snmp:ip-group-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>
                    <StyledControlGroup labelWidth={140} label="Port" help="Leave blank to use port 161.">
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:port-input" value={InvCtx.port} onChange={handleChangePort} error={(!!(ValCtx.portErrors))}/>
                            {((ValCtx.portErrors) ? ValCtx.portErrors.map((el) => <P data-test="sc4snmp:port-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup label="SNMP version" labelWidth={140}>
                        <Select data-test="sc4snmp:form:select-version" defaultValue={InvCtx.version} value={InvCtx.version} onChange={handleChangeVersion}>
                            <Select.Option data-test="sc4snmp:form:version-1" label="1" value="1"/>
                            <Select.Option data-test="sc4snmp:form:version-2c" label="2c" value="2c"/>
                            <Select.Option data-test="sc4snmp:form:version-3" label="3" value="3"/>
                        </Select>
                        {ValCtx.versionErrors?.map((message) => <P key={message} style={validationMessage}>{message}</P>)}
                    </StyledControlGroup>

                    <StyledControlGroup label="Community" labelWidth={140}>
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:community-input" value={InvCtx.community} onChange={handleChangeCommunity} error={(!!(ValCtx.communityErrors))}/>
                            {((ValCtx.communityErrors) ? ValCtx.communityErrors.map((el) => <P data-test="sc4snmp:community-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup label="Secret" labelWidth={140}>
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:secret-input" value={InvCtx.secret} onChange={handleChangeSecret} error={(!!(ValCtx.secretErrors))}/>
                            {((ValCtx.secretErrors) ? ValCtx.secretErrors.map((el) => <P data-test="sc4snmp:secret-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup label="Security Engine" labelWidth={140}>
                        <ValidationGroup>
                            <Text data-test="sc4snmp:form:security-engine-input" value={InvCtx.securityEngine} onChange={handleChangeSecurityEngine} error={(!!(ValCtx.securityEngineErrors))}/>
                            {((ValCtx.securityEngineErrors) ? ValCtx.securityEngineErrors.map((el) => <P data-test="sc4snmp:security-engine-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup label="Walk Interval (s)" labelWidth={140}>
                        <ValidationGroup>
                            <Number data-test="sc4snmp:form:walk-interval-input" value={InvCtx.walkInterval} onChange={handleChangeWalkInterval} error={(!!(ValCtx.walkIntervalErrors))}/>
                            {((ValCtx.walkIntervalErrors) ? ValCtx.walkIntervalErrors.map((el) => <P data-test="sc4snmp:walk-interval-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup label="Max OID to process" labelWidth={140}>
                        <ValidationGroup>
                            <Number data-test="sc4snmp:form:max-oid-to-process-input" value={typeof InvCtx.maxOidToProcess === 'number' ? InvCtx.maxOidToProcess : undefined} onChange={handleChangeMaxOidToProcess} error={(!!(ValCtx.maxOidToProcessErrors))}/>
                            {((ValCtx.maxOidToProcessErrors) ? ValCtx.maxOidToProcessErrors.map((el) => <P data-test="sc4snmp:max-oid-to-process-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledControlGroup label="Profiles" labelWidth={140}>
                        <ValidationGroup>
                            <Multiselect data-test="sc4snmp:form:profiles-multiselect" onChange={handleChange} defaultValues={InvCtx.profiles} error={(!!(ValCtx.profilesErrors))}>
                                {initProfiles.map((v) => (<Multiselect.Option data-test="sc4snmp:form:profile" key={createDOMID()} label={v} value={v} />))}
                            </Multiselect>
                            {((ValCtx.profilesErrors) ? ValCtx.profilesErrors.map((el) => <P data-test="sc4snmp:profiles-error" key={createDOMID()} style={validationMessage}>{el}</P>) : <P/>)}
                        </ValidationGroup>
                    </StyledControlGroup>

                    <StyledFormSection>
                        <span id={smartProfilesLabelId}>Smart Profiles enabled</span>
                        <RadioBar
                            data-test="sc4snmp:form:smart-profiles"
                            labelledBy={smartProfilesLabelId}
                            value={InvCtx.smartProfiles}
                            onChange={handleChangeSmartProfiles}
                        >
                            <RadioBar.Option data-test="sc4snmp:form:smart-profile-true" value label="true"/>
                            <RadioBar.Option data-test="sc4snmp:form:smart-profile-false" value={false} label="false"/>
                        </RadioBar>
                    </StyledFormSection>

                </StyledModalBody>
                <Modal.Footer>
                    <Button data-test="sc4snmp:form:cancelbutton" appearance="secondary" onClick={handleRequestClose} label="Cancel" />
                    <Button data-test="sc4snmp:form:submit-form-button" appearance="primary" label="Submit" onClick={handleApply} />
                </Modal.Footer>
            </Modal>
        </div>
    );
}

export default AddInventoryModal;
